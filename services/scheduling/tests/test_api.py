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


# ---- hand-off to the front desk: a card must exist whenever the patient is told someone will help ----


def handoff(c, session="s1", key="k-1234567890"):
    headers = {"Idempotency-Key": key} if key else {}
    return c.post("/w1/handoff", json={"session_id": session}, headers=headers)


def test_the_patient_choosing_the_front_desk_queues_a_card_with_a_code_not_text():
    repo = mem_repo()
    r = handoff(client(repo=repo))
    assert r.status_code == 200 and r.json()["status"] == "queued"
    [t] = repo.tickets
    assert (t["kind"], t["reason"], t["patient_id"]) == (
        "front_desk",
        "patient_requested",
        P1,
    )


def test_handoff_needs_a_key_and_asking_twice_makes_one_card():
    repo = mem_repo()
    c = client(repo=repo)
    assert handoff(c, key=None).status_code == 400
    assert repo.tickets == []
    handoff(c)
    handoff(c, key="another-key-123456")
    assert len(repo.tickets) == 1


def test_a_handoff_the_graph_already_queued_is_not_queued_twice():
    repo = mem_repo()
    c = client(repo=repo)
    c.post("/w1/triage", json={"session_id": "s9", "text": "I don't feel well"})
    c.post(
        "/w1/triage", json={"session_id": "s9", "text": "just tired and unwell"}
    )  # two unclear turns: graph hands off
    assert [t["reason"] for t in repo.tickets] == ["low_confidence"]
    handoff(
        c, session="s9"
    )  # then the patient also taps the button for the same conversation
    assert len(repo.tickets) == 1


def test_a_failed_handoff_says_so_and_never_claims_help_is_coming():
    repo = mem_repo()

    def boom(**kw):
        raise RuntimeError("database down")

    repo.create_desk_ticket = boom
    r = handoff(client(repo=repo))
    assert r.status_code == 500
    assert "could not reach the front desk" in r.json()["error"]["message"]


def test_no_doctors_for_the_specialty_also_queues_a_card():
    from services.scheduling.repo import MemRepo

    repo = MemRepo(specialties=())  # nobody to book
    r = client(repo=repo).post(
        "/w1/triage",
        json={"session_id": "s2", "text": "my knee hurts and is swollen", "age": 34},
    )
    assert r.json().get("handoff") == "front_desk"
    assert [t["reason"] for t in repo.tickets] == ["no_doctors"]
