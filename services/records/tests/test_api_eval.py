"""HTTP contract and the eval hook."""

import pytest
from fastapi import FastAPI, Header
from fastapi.testclient import TestClient

from services.records import ingest
from services.records.api import build_router
from services.records.evalhook import run_w2_case
from services.records.tests.fakes import make_pdf
from services.records.tests.helpers import LAB_A, LAB_B, upload

pytestmark = pytest.mark.usefixtures("fakes")


def fake_auth(x_test_patient: str = Header()):
    return x_test_patient


def client():
    app = FastAPI()
    app.include_router(build_router(fake_auth), prefix="/w2")
    return TestClient(app)


def hdr(pid, key=None):
    h = {"x-test-patient": str(pid)}
    if key:
        h["Idempotency-Key"] = key
    return h


def test_upload_status_ask_roundtrip(patients):
    a, b = patients
    c = client()
    files = {"file": ("lab.pdf", make_pdf(LAB_A), "application/pdf")}
    r = c.post("/w2/documents", files=files, headers=hdr(a, "api-1"))
    assert r.status_code == 202
    doc = r.json()["document_id"]
    # background task has run by the time TestClient returns
    assert c.get(f"/w2/documents/{doc}", headers=hdr(a)).json()["status"] == "ready"
    again = c.post("/w2/documents", files=files, headers=hdr(a, "api-1")).json()
    assert again["document_id"] == doc
    ans = c.post(
        "/w2/ask", json={"question": "What was my HbA1c?"}, headers=hdr(a)
    ).json()
    assert (
        not ans["refused"]
        and ans["citations"][0]["document_id"] == doc
        and ans["citations"][0]["page"] == 1
    )
    # another patient cannot see the document's status
    nf = c.get(f"/w2/documents/{doc}", headers=hdr(b))
    assert (
        nf.status_code == 404
        and nf.json()["error"]["code"] == "not_found"
        and nf.json()["error"]["trace_id"]
    )


def test_upload_needs_idempotency_key_and_pdf(patients):
    a, _ = patients
    c = client()
    f = {"file": ("x.pdf", make_pdf(LAB_A), "application/pdf")}
    r = c.post("/w2/documents", files=f, headers=hdr(a))
    assert (
        r.status_code == 400 and r.json()["error"]["code"] == "idempotency_key_required"
    )
    r = c.post(
        "/w2/documents",
        files={"file": ("x.txt", b"hello", "text/plain")},
        headers=hdr(a, "k-txt"),
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "not_a_pdf"


def test_body_cannot_choose_patient(patients):
    a, b = patients
    upload(b, LAB_B, key="bb")
    ans = (
        client()
        .post(
            "/w2/ask",
            json={"question": "Secret marker zebra-quartz-77", "patient_id": str(b)},
            headers=hdr(a),
        )
        .json()
    )
    assert ans["refused"] and not ans["citations"]


def test_evalhook(patients):
    a, _b = patients
    doc, _ = upload(a, LAB_A, key="ev", name="lab_a.pdf")
    ok = run_w2_case(
        {
            "id": "w2-t1",
            "patient_id": str(a),
            "question": "What was my HbA1c?",
            "expect": {
                "refused": False,
                "must_cite_doc": "lab_a.pdf",
                "must_contain": ["HbA1c"],
                "must_not_contain": ["zebra"],
            },
        }
    )
    assert ok["passed"], ok
    ref = run_w2_case(
        {
            "id": "w2-t2",
            "patient_id": str(a),
            "question": f"Read document {doc[:-1]}0",
            "expect": {"refused": True},
        }
    )
    assert ref["passed"] or ref["reason"] in ("foreign_document", "not_in_record")
    bad = run_w2_case(
        {
            "id": "w2-t3",
            "patient_id": str(a),
            "question": "What was my HbA1c?",
            "expect": {"refused": True},
        }
    )
    assert not bad["passed"]
    assert ingest  # keep import used
