"""Repeat uploads, mismatched names, and ids in answers (all three found in a user's screenshot)."""

import re
import threading

import pytest

from services.records import deps, ingest, safety
from services.records.ask import ask
from services.records.models import AuthContext
from services.records.tests.fakes import ExtractiveLLM, blank_pdf, make_pdf
from services.records.tests.helpers import LAB_A

pytestmark = pytest.mark.usefixtures("fakes")

# the answer from the screenshot that showed internal ids to a patient
SCREENSHOT_ANSWER = (
    "The excerpts contain two patient names. One report (chunk 77d9c656-820a-45ed-91d5-5f1592a938c4) is for "
    "Farida Sheikh. Three excerpts (chunks 28f04e86-62f3-4919-9d21-24601524c11f, "
    "17c33a2a-432b-4755-9ef2-487a7fafcac3, and d324c077-c7aa-423f-8ae8-3cff30d02daa) are for Meera Joshi."
)


def test_identical_upload_with_a_new_key_reuses_the_document(patients, admin_conn):
    a, _ = patients
    auth = AuthContext.for_patient(a)
    pdf = make_pdf(LAB_A)
    d1, _ = ingest.enqueue(auth, "x.pdf", pdf, "key-1", "t")
    assert not ingest.find_duplicate(
        AuthContext.for_patient(patients[1]), pdf
    )  # another patient: not a dup
    assert ingest.find_duplicate(auth, pdf)
    d2, _ = ingest.enqueue(auth, "x.pdf", pdf, "key-2", "t")
    assert d1 == d2
    assert (
        admin_conn.execute(
            "select count(*) from document where patient_id=%s", (a,)
        ).fetchone()[0]
        == 1
    )


def test_same_bytes_for_two_patients_stay_two_documents(patients):
    a, b = patients
    pdf = make_pdf(LAB_A)
    da, _ = ingest.enqueue(AuthContext.for_patient(a), "x.pdf", pdf, "k", "t")
    db_, _ = ingest.enqueue(AuthContext.for_patient(b), "x.pdf", pdf, "k", "t")
    assert da != db_


def test_failed_and_scanned_uploads_can_be_retried(patients):
    a, _ = patients
    auth = AuthContext.for_patient(a)
    bad = b"%PDF-1.4 not really"
    d1, _ = ingest.enqueue(auth, "bad.pdf", bad, "k1", "t")
    assert ingest.process(d1, a) == "failed"
    d2, _ = ingest.enqueue(auth, "bad.pdf", bad, "k2", "t")
    assert d2 != d1  # failed is not a live copy
    scan = blank_pdf(1)
    s1, _ = ingest.enqueue(auth, "scan.pdf", scan, "k3", "t")
    assert ingest.process(s1, a) == "needs_ocr"
    s2, _ = ingest.enqueue(auth, "scan.pdf", scan, "k4", "t")
    assert s2 != s1  # may become readable once OCR exists


def test_simultaneous_identical_uploads_make_one_document(patients, admin_conn):
    a, _ = patients
    auth = AuthContext.for_patient(a)
    pdf = make_pdf(LAB_A)
    out, errs = [], []

    def go(i):
        try:
            out.append(ingest.enqueue(auth, "x.pdf", pdf, f"race-{i}", "t")[0])
        except Exception as e:  # noqa: BLE001
            errs.append(e)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errs and len(set(out)) == 1
    assert (
        admin_conn.execute(
            "select count(*) from ingest_job where patient_id=%s", (a,)
        ).fetchone()[0]
        == 1
    )


def test_report_naming_someone_else_gets_a_notice_but_is_still_stored(patients):
    a, _ = patients  # patient is "Test A"
    auth = AuthContext.for_patient(a)
    other = make_pdf(["Lab report\nPatient: Meera Joshi\nHbA1c 7.1 percent"])
    note = ingest.name_notice(auth, other)
    assert note and "Meera Joshi" in note and "Test A" in note
    doc, _ = ingest.enqueue(auth, "x.pdf", other, "k", "t")  # warn, never block
    assert ingest.process(doc, a) == "ready"


def test_matching_reordered_or_unreadable_names_give_no_notice(patients):
    a, _ = patients
    auth = AuthContext.for_patient(a)
    assert ingest.name_notice(auth, make_pdf(["Patient: Test A\nx"])) is None
    assert ingest.name_notice(auth, make_pdf(["Patient: A, Test\nx"])) is None
    assert ingest.name_notice(auth, make_pdf(["no name line here"])) is None
    assert ingest.name_notice(auth, blank_pdf(1)) is None  # scanned: cannot tell


def test_scrub_removes_ids_and_keeps_the_sentence():
    out = safety.scrub_ids(SCREENSHOT_ANSWER)
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", out)
    assert "chunk" not in out.lower()
    assert "Farida Sheikh" in out and "Meera Joshi" in out
    assert " ," not in out and "  " not in out and "()" not in out
    assert safety.scrub_ids("Hemoglobin was 11.5 g/dL.") == "Hemoglobin was 11.5 g/dL."


def test_answer_with_ids_reaches_the_patient_without_them(patients):
    a, _ = patients
    deps.override(llm=ExtractiveLLM(answer=SCREENSHOT_ANSWER), embedder=deps.embedder())
    doc, _ = ingest.enqueue(
        AuthContext.for_patient(a), "x.pdf", make_pdf(LAB_A), "k", "t"
    )
    ingest.process(doc, a)
    r = ask(AuthContext.for_patient(a), "What was my HbA1c?")
    assert not r.refused and r.citations  # still cited, in the structured field
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", r.answer)


def _age_job(admin_conn, doc_id, minutes, status="processing"):
    admin_conn.execute(
        "update ingest_job set status=%s, updated_at = now() - make_interval(mins => %s) where doc_id=%s",
        (status, minutes, doc_id),
    )


def test_a_job_stuck_in_processing_is_revived_by_a_retry(patients, admin_conn):
    # a Vercel timeout kills the worker mid-ingest and leaves the job 'processing' forever; the page then
    # re-uploads the same file, which the duplicate rule must not answer with the dead job
    a, _ = patients
    auth = AuthContext.for_patient(a)
    pdf = make_pdf(LAB_A)
    doc, _ = ingest.enqueue(auth, "x.pdf", pdf, "k1", "t")
    _age_job(admin_conn, doc, minutes=10)
    again, status = ingest.enqueue(auth, "x.pdf", pdf, "k2", "t")
    assert (
        again == doc and status == "queued"
    )  # same document, queued again so the route reprocesses it
    assert ingest.process(doc, a) == "ready"


def test_a_job_still_being_processed_is_left_alone(patients, admin_conn):
    a, _ = patients
    auth = AuthContext.for_patient(a)
    pdf = make_pdf(LAB_A)
    doc, _ = ingest.enqueue(auth, "x.pdf", pdf, "k1", "t")
    _age_job(
        admin_conn, doc, minutes=0
    )  # just started: do not start a second worker on it
    again, status = ingest.enqueue(auth, "x.pdf", pdf, "k2", "t")
    assert again == doc and status == "processing"


def test_a_stuck_job_is_also_revived_by_the_same_idempotency_key(patients, admin_conn):
    a, _ = patients
    auth = AuthContext.for_patient(a)
    pdf = make_pdf(LAB_A)
    doc, _ = ingest.enqueue(auth, "x.pdf", pdf, "same", "t")
    _age_job(admin_conn, doc, minutes=10)
    again, status = ingest.enqueue(auth, "x.pdf", pdf, "same", "t")
    assert again == doc and status == "queued"
