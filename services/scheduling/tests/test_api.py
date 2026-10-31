from fakes import FakeLLM, mem_repo
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver

from services.scheduling.api import build_router

P1 = "11111111-1111-1111-1111-111111111111"
P2 = "22222222-2222-2222-2222-222222222222"


def client(patient=P1, repo=None):
    # the auth dependency is Lane 1's; here it is a stub returning a fixed patient
    app = FastAPI()
    app.include_router(
        build_router(
            lambda: patient,
            repo=repo or mem_repo(),
            llm=FakeLLM(),
            checkpointer=MemorySaver(),
        ),
        prefix="/w1",
    )
    return TestClient(app)


def test_red_flag_contract():
    r = client().post(
        "/w1/triage",
        json={"session_id": "s1", "text": "crushing chest pain going to my left arm"},
    )
    assert (
        r.status_code == 200
        and r.json()["status"] == "red_flag"
        and "112" in r.json()["message"]
    )
    assert "options" not in r.json()


def test_triage_then_choose_then_replay():
    repo = mem_repo()
    c = client(repo=repo)
    t = c.post(
        "/w1/triage",
        json={"session_id": "s1", "text": "my knee hurts and is swollen", "age": 34},
    ).json()
    assert (
        t["status"] == "shortlist"
        and t["specialty"] == "orthopedics"
        and len(t["options"]) == 3
    )
    assert set(t["options"][0]) >= {
        "doctor_id",
        "name",
        "specialty",
        "clinic",
        "slot_id",
        "start",
    }
    body = {
        "session_id": "s1",
        "slot_id": t["options"][0]["slot_id"],
        "idempotency_key": "client-key-0001",
    }
    b1 = c.post("/w1/choose", json=body).json()
    b2 = c.post("/w1/choose", json=body).json()
    assert (
        b1["status"] == "booked"
        and b2["booking_id"] == b1["booking_id"]
        and len(repo.appts) == 1
    )


def test_choose_without_triage_is_error_shape():
    r = client().post(
        "/w1/choose",
        json={
            "session_id": "nope",
            "slot_id": "x",
            "idempotency_key": "client-key-0002",
        },
    )
    assert r.status_code == 409
    e = r.json()["error"]
    assert e["code"] == "no_pending_choice" and e["trace_id"]


def test_other_patient_cannot_resume_my_session():
    repo = mem_repo()
    t = (
        client(P1, repo)
        .post("/w1/triage", json={"session_id": "s1", "text": "knee pain"})
        .json()
    )
    r = client(P2, repo).post(
        "/w1/choose",
        json={
            "session_id": "s1",
            "slot_id": t["options"][0]["slot_id"],
            "idempotency_key": "client-key-0003",
        },
    )
    assert r.status_code == 409 and not repo.appts


def test_slot_not_offered_is_422():
    repo = mem_repo()
    c = client(repo=repo)
    t = c.post("/w1/triage", json={"session_id": "s1", "text": "knee pain"}).json()
    offered = {o["slot_id"] for o in t["options"]}
    other = next(s for s in repo.slots if s not in offered)
    r = c.post(
        "/w1/choose",
        json={
            "session_id": "s1",
            "slot_id": other,
            "idempotency_key": "client-key-0004",
        },
    )
    assert (
        r.status_code == 422
        and r.json()["error"]["code"] == "invalid_choice"
        and not repo.appts
    )


def test_validation_error_for_missing_key():
    r = client().post("/w1/choose", json={"session_id": "s", "slot_id": "x"})
    assert r.status_code == 422
