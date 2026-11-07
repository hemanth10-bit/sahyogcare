"""Consultation scribe (ADR-20): roles, grounding, review and signing, pharmacy lines, patient view, S5/S6/S7/S10."""

import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import auth as auth_mod
from api.app import create_app
from services.scheduling.repo import PgRepo
from services.scribe import drafter, notify
from services.scribe.models import MedLine, ScribeDraft

PARACETAMOL = (
    "Sore throat and fever for three days. Temperature 38.2, throat red. Assessment: tonsillitis. "
    "Plan: paracetamol 500 milligram three times a day for five days. Order a complete blood count."
)


@pytest.fixture
def db():
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        from data.seed import seed

        seed(os.environ["DATABASE_URL"])
        wipe(c)
        yield c
        wipe(c)


def wipe(c):
    c.execute(
        "truncate rx_fulfilment, prescription, note_comment, clinical_note, encounter"
    )
    c.execute("delete from desk_ticket")
    c.execute("delete from appointment")
    c.execute("delete from patient where auth_user_id is not null")
    c.execute("update medicine_stock set qty = 300, as_of = now()")


@pytest.fixture
def web(monkeypatch, db):
    monkeypatch.setenv("AUTH_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    auth_mod._cache.clear()
    auth_mod._patients.clear()
    ids, links = {}, {}

    def fake_fetch(token):
        if not token.startswith("tok-"):
            raise auth_mod.ApiError(401, "unauthorized", "invalid or expired token")
        name = token[4:]
        meta = {}
        if name.startswith("doc-"):
            meta = {
                "role": "doctor",
                **({"doctor_id": links[name]} if name in links else {}),
            }
        elif name.startswith("rx-"):
            meta = {"role": "pharmacist"}
        elif name.startswith("staff-"):
            meta = {"role": "front_desk"}
        return {
            "id": ids.setdefault(name, str(uuid.uuid4())),
            "email_confirmed_at": "2026-11-02T00:00:00Z",
            "user_metadata": {"full_name": name.title()},
            "app_metadata": meta,
        }

    monkeypatch.setattr(auth_mod, "_fetch_user", fake_fetch)
    monkeypatch.setattr(notify, "SENT", [])
    drafter.override(None)
    client = TestClient(create_app(), raise_server_exceptions=False)
    client.ids, client.links = ids, links
    yield client
    drafter.override(None)
    auth_mod._cache.clear()
    auth_mod._patients.clear()


def h(name, key=True):
    return {
        "Authorization": f"Bearer tok-{name}",
        **({"Idempotency-Key": uuid.uuid4().hex} if key else {}),
    }


def patient_id(web, db, name="asha"):
    assert web.get("/me", headers=h(name)).status_code == 200
    return db.execute(
        "select patient_id from patient where auth_user_id = %s", (web.ids[name],)
    ).fetchone()[0]


def book(db, patient):
    slot = db.execute(
        """select sl.slot_id, sl.doctor_id from slot sl where sl.starts_at > now() + interval '2 days' and sl.capacity > 0
           and not exists (select 1 from appointment a where a.slot_id = sl.slot_id) order by sl.starts_at limit 1"""
    ).fetchone()
    b = PgRepo().book(
        patient_id=str(patient),
        slot_id=str(slot[0]),
        idempotency_key=uuid.uuid4().hex,
        trace_id="t",
    )
    return str(b.booking_id), str(slot[1])


def visit(web, db, text=PARACETAMOL, doctor="doc-rao"):
    """A patient with a booking, a doctor linked to it, and an encounter with a transcript submitted."""
    pid = patient_id(web, db)
    appt, doc_id = book(db, pid)
    web.links[doctor] = doc_id
    enc = web.post(
        "/scribe/encounters", json={"appt_id": appt}, headers=h(doctor)
    ).json()["encounter_id"]
    r = web.post(
        f"/scribe/encounters/{enc}/transcript", json={"text": text}, headers=h(doctor)
    )
    assert r.status_code == 200, r.text
    return enc, r.json(), appt


def review(web, note_id, doctor="doc-rao"):
    """The doctor sends the lines and the pharmacist confirms every one (ADR-20 addendum 2)."""
    r = web.post(f"/scribe/notes/{note_id}/send-to-pharmacy", headers=h(doctor))
    if r.status_code == 200:
        for line in web.get("/pharmacy/queue", headers=h("rx-imran")).json()["lines"]:
            if line["stage"] == "review":
                c = web.post(
                    f"/pharmacy/lines/{line['rx_id']}/confirm", headers=h("rx-imran")
                )
                assert c.status_code == 200, c.text
    return r


def sign(web, note_id, doctor="doc-rao", reviewed=True):
    if reviewed:
        review(web, note_id, doctor)
    return web.post(f"/scribe/notes/{note_id}/sign", headers=h(doctor))


# ------------------------------------------------------------------ roles
def test_each_staff_role_only_opens_its_own_pages(web, db):
    web.links["doc-rao"] = str(uuid.uuid4())
    assert web.get("/scribe/day").status_code == 401
    assert web.get("/scribe/day", headers=h("doc-rao")).status_code == 200
    for tok in ("rx-imran", "staff-meena", "asha"):  # pharmacist, front desk, patient
        assert web.get("/scribe/day", headers=h(tok)).status_code == 403, tok
    assert web.get("/pharmacy/queue", headers=h("rx-imran")).status_code == 200
    for tok in ("doc-rao", "staff-meena", "asha"):
        assert web.get("/pharmacy/queue", headers=h(tok)).status_code == 403, tok
    for tok in ("doc-rao", "rx-imran"):  # neither may use the front desk
        assert web.get("/desk/queue", headers=h(tok)).status_code == 403, tok
    assert web.get("/desk/queue", headers=h("staff-meena")).status_code == 200


def test_a_doctor_account_needs_a_linked_doctor_profile(web):
    assert (
        web.get("/scribe/day", headers=h("doc-new")).status_code == 403
    )  # role set, doctor_id not


def test_staff_accounts_are_not_patients(web):
    assert web.get("/visits", headers=h("doc-rao")).status_code == 403
    assert web.get("/visits", headers=h("rx-imran")).status_code == 403


# ------------------------------------------------------------------ the main flow
def test_draft_then_sign_then_pharmacy_and_patient_see_it(web, db):
    _, v, appt = visit(web, db)
    note = v["note"]
    assert note["status"] == "draft" and note["version"] == 1
    assert note["soap"]["A"] == ["tonsillitis."] or "tonsillitis" in " ".join(
        note["soap"]["A"]
    )
    (m,) = note["soap"]["medicines"]
    assert (
        m["molecule"] == "paracetamol"
        and m["dose"] == "500 mg"
        and m["stock"]["flag"] == "in_stock"
    )
    # S5: a draft is invisible to the patient and the pharmacy, and writes no prescription lines
    assert web.get("/visits", headers=h("asha")).json() == {"visits": []}
    assert web.get("/pharmacy/queue", headers=h("rx-imran")).json() == {"lines": []}
    assert db.execute("select count(*) from prescription").fetchone()[0] == 0

    r = sign(web, note["note_id"])
    assert r.status_code == 200 and r.json()["note"]["status"] == "signed"
    assert notify.SENT[-1]["tests_ordered"] is True  # E5-7, only after signing
    assert (
        db.execute(
            "select status from appointment where appt_id = %s", (appt,)
        ).fetchone()[0]
        == "attended"
    )

    (line,) = web.get("/pharmacy/queue", headers=h("rx-imran")).json()["lines"]
    assert line["molecule"] == "paracetamol" and line["stock"]["flag"] == "in_stock"
    assert not (
        {"soap", "note", "S", "O", "A", "P", "transcript", "tests_ordered"} & set(line)
    )  # lines only

    (vis,) = web.get("/visits", headers=h("asha")).json()["visits"]
    assert vis["medicines"][0][
        "status"
    ] == "Sent to the pharmacy" and "tonsillitis" in " ".join(vis["note"]["A"])
    assert (
        db.execute(
            "select count(*) from audit_event where purpose = 'doctor_sign_note'"
        ).fetchone()[0]
        == 1
    )


def test_a_signed_note_cannot_change_and_a_retry_of_sign_is_harmless(web, db):
    _, v, _ = visit(web, db)
    nid = v["note"]["note_id"]
    assert sign(web, nid).status_code == 200
    assert sign(web, nid).status_code == 200  # retry
    assert (
        db.execute("select count(*) from prescription").fetchone()[0] == 1
    )  # not doubled
    with pytest.raises(psycopg.errors.RaiseException):  # S6, in the database itself
        db.execute(
            "update clinical_note set soap_json = '{}' where note_id = %s", (nid,)
        )
    r = web.post(f"/scribe/notes/{nid}/edit", json={"S": ["x"]}, headers=h("doc-rao"))
    assert r.status_code == 409


def test_another_doctor_cannot_open_or_sign_it(web, db):
    enc, v, _ = visit(web, db)
    web.links["doc-sen"] = str(uuid.uuid4())  # a different doctor row
    assert web.get(f"/scribe/encounters/{enc}", headers=h("doc-sen")).status_code == 404
    assert sign(web, v["note"]["note_id"], "doc-sen").status_code == 404


def test_writes_need_an_idempotency_key(web, db):
    enc, v, appt = visit(web, db)
    nid = v["note"]["note_id"]
    for path, body in [
        ("/scribe/encounters", {"appt_id": appt}),
        (f"/scribe/notes/{nid}/send-to-pharmacy", None),
        (f"/scribe/encounters/{enc}/transcript", {"text": "abc def"}),
        (f"/scribe/notes/{nid}/edit", {"S": ["x"]}),
        (f"/scribe/notes/{nid}/reject", {"comment": "no"}),
        (f"/scribe/notes/{nid}/sign", None),
    ]:
        r = web.post(path, json=body, headers=h("doc-rao", key=False))
        assert r.status_code == 400, path


# ------------------------------------------------------------------ S7: nothing the doctor did not say
class Lying:
    """A model that prescribes things nobody said, to prove the guard and not the model keeps them out."""

    def complete(self, prompt, schema, *, trace_id, timeout_s=20):
        return ScribeDraft(
            plan=["rest"],
            medicines=[
                MedLine(
                    said="ciprofloxacin", molecule="ciprofloxacin", dose="500 mg"
                ),  # never said
                MedLine(
                    said="antibiotic", molecule="amoxicillin", dose="500 mg"
                ),  # class said, molecule invented
                MedLine(
                    said="paracetamol",
                    molecule="paracetamol",
                    dose="650 mg",
                    duration="9 days",
                ),  # dose invented
            ],
        )


def test_the_model_cannot_slip_in_a_medicine_or_a_dose(web, db):
    drafter.override(Lying())
    _, v, _ = visit(
        web, db, text="Fever. Plan: an antibiotic, and paracetamol if needed. Rest."
    )
    meds = {m["said"]: m for m in v["note"]["soap"]["medicines"]}
    assert "ciprofloxacin" not in meds  # not in the transcript: dropped
    assert (
        meds["antibiotic"]["molecule"] is None
        and meds["antibiotic"]["display"] == "[doctor to specify]"
    )
    assert (
        meds["paracetamol"]["dose"] is None and meds["paracetamol"]["duration"] is None
    )  # numbers never said
    assert v["note"]["soap"]["warnings"]


def test_a_line_still_saying_doctor_to_specify_blocks_signing_until_named(web, db):
    _, v, _ = visit(web, db, text="Review. Plan: an antibiotic for five days.")
    note = v["note"]
    assert note["soap"]["medicines"][0]["display"] == "[doctor to specify]"
    r = sign(web, note["note_id"])
    assert r.status_code == 409 and "doctor to specify" in r.json()["error"]["message"]
    assert db.execute("select count(*) from prescription").fetchone()[0] == 0
    ok = web.post(
        f"/scribe/notes/{note['note_id']}/edit",
        json={
            "medicines": [
                {
                    "said": "antibiotic",
                    "molecule": "Amoxicillin",
                    "dose": "500 mg",
                    "duration": "5 days",
                }
            ]
        },
        headers=h("doc-rao"),
    )
    assert (
        ok.status_code == 200
        and ok.json()["note"]["soap"]["medicines"][0]["molecule"] == "amoxicillin"
    )
    assert sign(web, note["note_id"]).status_code == 200


# ------------------------------------------------------------------ review, stock, pharmacist
def test_reject_redrafts_with_the_comment_and_stores_nothing_final(web, db):
    _, v, _ = visit(web, db)
    nid = v["note"]["note_id"]
    r = web.post(
        f"/scribe/notes/{nid}/reject",
        json={"comment": "Dose is 200 milligram"},
        headers=h("doc-rao"),
    )
    assert r.status_code == 200
    note = r.json()["note"]
    assert (
        note["status"] == "draft"
        and note["redraft_count"] == 1
        and note["comments"] == ["Dose is 200 milligram"]
    )
    assert db.execute("select count(*) from prescription").fetchone()[0] == 0


def test_stock_flags_are_shown_and_a_stale_feed_is_never_in_stock(web, db):
    db.execute("update medicine_stock set qty = 12 where medicine_id = 'paracetamol'")
    _, v, _ = visit(web, db)
    assert v["note"]["soap"]["medicines"][0]["stock"]["flag"] == "low"
    db.execute(
        "update medicine_stock set qty = 500, as_of = now() - interval '3 days' where medicine_id = 'paracetamol'"
    )
    enc = v["encounter_id"]
    assert (
        web.get(f"/scribe/encounters/{enc}", headers=h("doc-rao")).json()["note"][
            "soap"
        ]["medicines"][0]["stock"]["flag"]
        == "unknown"
    )
    db.execute(
        "update medicine_stock set qty = 0, as_of = now() where medicine_id = 'paracetamol'"
    )
    assert (
        web.get(f"/scribe/encounters/{enc}", headers=h("doc-rao")).json()["note"][
            "soap"
        ]["medicines"][0]["stock"]["flag"]
        == "out_of_stock"
    )


def test_the_pharmacist_decides_substitutions_and_the_system_never_does(web, db):
    db.execute("update medicine_stock set qty = 0 where medicine_id = 'paracetamol'")
    _, v, _ = visit(web, db)
    sign(web, v["note"]["note_id"])
    (line,) = web.get("/pharmacy/queue", headers=h("rx-imran")).json()["lines"]
    assert (
        line["stock"]["flag"] == "out_of_stock" and line["status"] == "confirmed"
    )  # flagged, nothing applied
    assert (
        db.execute(
            "select count(*) from rx_fulfilment where action in ('dispensed', 'substituted', 'unavailable')"
        ).fetchone()[0]
        == 0
    )
    rx = line["rx_id"]
    assert (
        web.post(
            f"/pharmacy/lines/{rx}/substitute", json={}, headers=h("rx-imran")
        ).status_code
        == 422
    )
    r = web.post(
        f"/pharmacy/lines/{rx}/substitute",
        json={"detail": "Gave ibuprofen 400 mg"},
        headers=h("rx-imran"),
    )
    assert r.status_code == 200
    assert (
        web.post(f"/pharmacy/lines/{rx}/dispense", headers=h("rx-imran")).status_code
        == 409
    )
    (vis,) = web.get("/visits", headers=h("asha")).json()["visits"]
    assert vis["medicines"][0]["status"].startswith("Given by the pharmacy")
    with pytest.raises(psycopg.errors.RaiseException):
        db.execute("delete from rx_fulfilment")  # append-only


def test_amending_a_signed_note_makes_a_new_version_and_supersedes_old_lines(web, db):
    enc, v, _ = visit(web, db)
    n1 = v["note"]["note_id"]
    sign(web, n1)
    hash1 = db.execute(
        "select hash from clinical_note where note_id = %s", (n1,)
    ).fetchone()[0]
    r = web.post(f"/scribe/encounters/{enc}/amend", headers=h("doc-rao"))
    n2 = r.json()["note"]
    assert n2["version"] == 2 and n2["status"] == "draft" and n2["note_id"] != n1
    web.post(
        f"/scribe/notes/{n2['note_id']}/edit",
        json={
            "medicines": [
                {
                    "said": "paracetamol",
                    "molecule": "paracetamol",
                    "dose": "500 mg",
                    "duration": "3 days",
                }
            ]
        },
        headers=h("doc-rao"),
    )
    assert sign(web, n2["note_id"]).status_code == 200
    assert (
        db.execute(
            "select hash from clinical_note where note_id = %s", (n1,)
        ).fetchone()[0]
        == hash1
    )  # untouched
    lines = web.get("/pharmacy/queue", headers=h("rx-imran")).json()["lines"]
    assert sorted(x["status"] for x in lines) == ["confirmed", "superseded"]
    (vis,) = web.get("/visits", headers=h("asha")).json()["visits"]
    assert vis["version"] == 2 and vis["medicines"][0]["duration"] == "3 days"


def test_a_patient_sees_only_their_own_visits(web, db):
    visit(web, db)
    nid = db.execute("select note_id from clinical_note").fetchone()[0]
    sign(web, str(nid))
    assert len(web.get("/visits", headers=h("asha")).json()["visits"]) == 1
    patient_id(web, db, "ravi")
    assert web.get("/visits", headers=h("ravi")).json() == {"visits": []}


# ------------------------------------------------------------------ pharmacy reviews before the doctor signs
def queue(web):
    return web.get("/pharmacy/queue", headers=h("rx-imran")).json()["lines"]


def send(web, note_id):
    return web.post(f"/scribe/notes/{note_id}/send-to-pharmacy", headers=h("doc-rao"))


def test_the_pharmacy_sees_lines_only_after_send_and_never_the_note(web, db):
    _, v, _ = visit(web, db)
    nid = v["note"]["note_id"]
    assert queue(web) == []  # a draft is private until the doctor sends it
    r = send(web, nid)
    assert r.status_code == 200
    assert r.json()["note"]["soap"]["medicines"][0]["pharmacy"]["state"] == "waiting"
    (line,) = queue(web)
    assert line["stage"] == "review" and line["molecule"] == "paracetamol"
    assert not (
        {"soap", "note", "S", "O", "A", "P", "transcript", "tests_ordered"} & set(line)
    )
    assert web.get("/visits", headers=h("asha")).json() == {"visits": []}  # S5, patient


def test_signing_needs_every_line_confirmed_by_the_pharmacy(web, db):
    _, v, _ = visit(web, db)
    nid = v["note"]["note_id"]
    r = sign(web, nid, reviewed=False)  # never sent
    assert r.status_code == 409 and "not been sent" in r.json()["error"]["message"]
    send(web, nid)
    r = sign(web, nid, reviewed=False)  # sent, not answered
    assert r.status_code == 409 and "not answered" in r.json()["error"]["message"]
    assert (
        db.execute("select status from clinical_note").fetchone()[0] == "draft"
    )  # nothing final
    (line,) = queue(web)
    assert (
        web.post(
            f"/pharmacy/lines/{line['rx_id']}/confirm", headers=h("rx-imran")
        ).status_code
        == 200
    )
    assert sign(web, nid, reviewed=False).status_code == 200


def test_a_declined_line_blocks_signing_until_the_doctor_changes_it_and_it_is_confirmed(
    web, db
):
    _, v, _ = visit(web, db)
    nid = v["note"]["note_id"]
    send(web, nid)
    (line,) = queue(web)
    rx = line["rx_id"]
    assert (
        web.post(
            f"/pharmacy/lines/{rx}/decline", json={}, headers=h("rx-imran")
        ).status_code
        == 422
    )  # a reason is required
    d = web.post(
        f"/pharmacy/lines/{rx}/decline",
        json={"detail": "Only the 650 mg tablet is stocked"},
        headers=h("rx-imran"),
    )
    assert d.status_code == 200
    n = web.get(f"/scribe/encounters/{v['encounter_id']}", headers=h("doc-rao")).json()[
        "note"
    ]
    ph = n["soap"]["medicines"][0]["pharmacy"]
    assert ph["state"] == "declined" and "650" in ph["reason"]
    r = sign(web, nid, reviewed=False)
    assert r.status_code == 409 and "declined" in r.json()["error"]["message"]

    # the doctor decides the change (S10: nobody else rewrites a line), then sends again
    med = dict(n["soap"]["medicines"][0], dose="650 mg")
    e = web.post(
        f"/scribe/notes/{nid}/edit", json={"medicines": [med]}, headers=h("doc-rao")
    )
    assert e.json()["note"]["soap"]["medicines"][0]["pharmacy"]["state"] == "not_sent"
    assert (
        sign(web, nid, reviewed=False).status_code == 409
    )  # the new dose was never sent
    assert send(web, nid).status_code == 200
    (new,) = queue(web)
    assert new["dose"] == "650 mg" and new["rx_id"] != rx  # the old line is gone
    web.post(f"/pharmacy/lines/{new['rx_id']}/confirm", headers=h("rx-imran"))
    assert sign(web, nid, reviewed=False).status_code == 200
    assert (
        db.execute(
            "select status from prescription where rx_id = %s", (rx,)
        ).fetchone()[0]
        == "withdrawn"
    )  # the old line is closed...
    assert db.execute(
        "select action, detail from rx_fulfilment where rx_id = %s", (rx,)
    ).fetchone() == (
        "declined",
        "Only the 650 mg tablet is stocked",
    )  # ...and the decline is on record


def test_editing_a_confirmed_line_means_the_pharmacy_must_see_it_again(web, db):
    """The doctor cannot sign something the pharmacy never reviewed: a changed line is a new line."""
    _, v, _ = visit(web, db)
    nid = v["note"]["note_id"]
    review(web, nid)
    n = web.get(f"/scribe/encounters/{v['encounter_id']}", headers=h("doc-rao")).json()[
        "note"
    ]
    assert n["ready_to_sign"] is True
    med = dict(n["soap"]["medicines"][0], duration="10 days")
    web.post(
        f"/scribe/notes/{nid}/edit", json={"medicines": [med]}, headers=h("doc-rao")
    )
    r = sign(web, nid, reviewed=False)
    assert r.status_code == 409
    assert (
        db.execute(
            "select count(*) from prescription where status = 'confirmed'"
        ).fetchone()[0]
        == 1
    )  # the old confirmation exists but no longer matches the note
    send(web, nid)  # withdraws the old line, proposes the new one
    assert sorted(
        x[0] for x in db.execute("select status from prescription").fetchall()
    ) == ["proposed", "withdrawn"]


def test_a_confirmed_line_is_not_dispensable_until_the_doctor_signs(web, db):
    _, v, _ = visit(web, db)
    nid = v["note"]["note_id"]
    review(web, nid)
    assert queue(web) == []  # answered, and not yet dispensable
    rx = db.execute("select rx_id from prescription").fetchone()[0]
    r = web.post(f"/pharmacy/lines/{rx}/dispense", headers=h("rx-imran"))
    assert r.status_code == 409 and "not signed" in r.json()["error"]["message"]
    assert sign(web, nid, reviewed=False).status_code == 200
    (line,) = queue(web)
    assert line["stage"] == "dispense"
    assert (
        web.post(f"/pharmacy/lines/{rx}/dispense", headers=h("rx-imran")).status_code
        == 200
    )


def test_a_line_removed_after_sending_is_withdrawn_and_cannot_be_confirmed(web, db):
    _, v, _ = visit(web, db)
    nid = v["note"]["note_id"]
    send(web, nid)
    (line,) = queue(web)
    web.post(f"/scribe/notes/{nid}/edit", json={"medicines": []}, headers=h("doc-rao"))
    assert send(web, nid).status_code == 409  # nothing left to send
    assert (
        db.execute("select status from prescription").fetchone()[0] == "proposed"
    )  # still open until the doctor signs or sends again
    assert sign(web, nid, reviewed=False).status_code == 200  # no lines: signs freely
    assert db.execute("select status from prescription").fetchone()[0] == "withdrawn"
    r = web.post(f"/pharmacy/lines/{line['rx_id']}/confirm", headers=h("rx-imran"))
    assert r.status_code == 409  # the doctor took it back


def test_the_pharmacy_cannot_review_what_the_doctor_has_not_sent(web, db):
    visit(web, db)
    assert (
        web.post(
            f"/pharmacy/lines/{uuid.uuid4()}/confirm", headers=h("rx-imran")
        ).status_code
        == 404
    )
    for role in ("doc-rao", "staff-desk", "asha"):  # only a pharmacist
        r = web.post(f"/pharmacy/lines/{uuid.uuid4()}/confirm", headers=h(role))
        assert r.status_code in (401, 403), role


def test_a_line_that_still_says_doctor_to_specify_cannot_be_sent(web, db):
    _, v, _ = visit(web, db, text="Plan: an antibiotic for five days.")
    r = send(web, v["note"]["note_id"])
    assert r.status_code == 409 and "doctor to specify" in r.json()["error"]["message"]
    assert queue(web) == []


# ------------------------------------------------------------------ speech to text
def test_dictation_audio_becomes_text_and_is_never_stored(web, db, monkeypatch):
    seen = []

    class Stub:
        def transcribe(self, audio):
            seen.append(len(audio))
            return "Plan: paracetamol 500 milligram twice a day."

    monkeypatch.setattr("services.agent.stt.get_transcriber", lambda: Stub())
    visit(web, db)  # links doc-rao to a doctor profile
    r = web.post(
        "/scribe/transcribe",
        content=b"\x1a\x45audio-bytes",
        headers=h("doc-rao", key=False),
    )
    assert r.status_code == 200 and r.json() == {
        "text": "Plan: paracetamol 500 milligram twice a day."
    }
    assert seen == [len(b"\x1a\x45audio-bytes")]
    # nothing about the audio or its text reached the database
    assert (
        db.execute(
            "select count(*) from encounter where transcript like '%twice a day%'"
        ).fetchone()[0]
        == 0
    )


def test_dictation_rejects_empty_oversized_and_other_roles(web, db, monkeypatch):
    visit(web, db)
    assert (
        web.post(
            "/scribe/transcribe", content=b"", headers=h("doc-rao", key=False)
        ).status_code
        == 422
    )
    big = b"0" * 3_000_001
    assert (
        web.post(
            "/scribe/transcribe", content=big, headers=h("doc-rao", key=False)
        ).status_code
        == 413
    )
    for who in ("rx-imran", "staff-desk", "asha"):
        r = web.post("/scribe/transcribe", content=b"abc", headers=h(who, key=False))
        assert r.status_code in (401, 403), who


def test_a_speech_service_failure_says_to_type_instead_and_leaks_nothing(
    web, db, monkeypatch
):
    class Broken:
        def transcribe(self, audio):
            raise RuntimeError("https://secret.example/token=abc")

    monkeypatch.setattr("services.agent.stt.get_transcriber", lambda: Broken())
    visit(web, db)
    r = web.post("/scribe/transcribe", content=b"abc", headers=h("doc-rao", key=False))
    assert r.status_code == 502 and "secret" not in r.text and "Type or paste" in r.text


# ------------------------------------------------------------------ observability (ADR-21): counts and codes, never text
@pytest.fixture
def spans():
    import json as _json

    from langfuse import Langfuse
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    from services.agent import tracing

    exp = InMemorySpanExporter()
    client = Langfuse(
        public_key="pk-" + uuid.uuid4().hex,
        secret_key="sk-test",
        base_url="http://127.0.0.1:9",
        span_exporter=exp,
        tracing_enabled=True,
    )
    tracing.configure(client)

    def got():
        client.flush()
        return exp.get_finished_spans()

    got.dump = lambda: _json.dumps(
        [[x.name, dict(x.attributes)] for x in got()], default=str
    )
    yield got
    tracing.reset()


def meta(span) -> dict:
    import json as _json

    pre = "langfuse.observation.metadata."
    return {
        k[len(pre) :]: _json.loads(v)
        for k, v in span.attributes.items()
        if k.startswith(pre)
    }


def test_the_scribe_flow_traces_each_guard_as_counts_and_codes_only(web, db, spans):
    _, v, _ = visit(web, db)
    nid = v["note"]["note_id"]
    sign(web, nid, reviewed=False)  # blocked: never sent
    review(web, nid)
    assert sign(web, nid, reviewed=False).status_code == 200
    by_name = {}
    for sp in spans():
        by_name.setdefault(sp.name, []).append(sp)
    assert meta(by_name["scribe.grounded"][0]) == {
        "lines": 1,
        "warnings": 0,
        "unspecified": 0,
    }
    assert meta(by_name["scribe.sign_blocked"][0]) == {"code": "not_sent"}
    assert meta(by_name["scribe.sent_to_pharmacy"][0]) == {"lines": 1}
    assert meta(by_name["pharmacy.answer"][0]) == {"action": "confirmed"}
    # the guard events sit inside the request's own trace
    roots = {x.context.span_id for x in spans() if x.name == "http.request"}
    assert all(x.parent.span_id in roots for x in by_name["scribe.sign_blocked"])
    dump = spans.dump()
    for word in (
        "tonsillitis",
        "paracetamol",
        "Sore throat",
        "500",
        "complete blood count",
        "Asha",
        "asha",
    ):
        assert word not in dump, word


def test_a_class_only_line_is_counted_not_named(web, db, spans):
    visit(web, db, text="Plan: an antibiotic for five days.")
    (g,) = [x for x in spans() if x.name == "scribe.grounded"]
    assert meta(g)["unspecified"] == 1
    assert "antibiotic" not in spans.dump()


def test_the_speech_route_traces_sizes_not_audio_or_text(web, db, spans, monkeypatch):
    class Stub:
        def transcribe(self, audio):
            return "Plan: warfarin five milligram nightly for Meera."

    monkeypatch.setattr("services.agent.stt.get_transcriber", lambda: Stub())
    visit(web, db)
    web.post("/scribe/transcribe", content=b"x" * 1234, headers=h("doc-rao", key=False))
    (t,) = [x for x in spans() if x.name == "stt.transcribe"]
    assert meta(t) == {"audio_bytes": 1234, "outcome": "ok", "text_chars": 48}
    assert "warfarin" not in spans.dump() and "Meera" not in spans.dump()
