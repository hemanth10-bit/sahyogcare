"""My appointments: a patient sees only their own bookings, split into upcoming and past, nothing else."""

import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import auth as auth_mod
from api.app import create_app
from services.scheduling.repo import PgRepo


@pytest.fixture
def db():
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        from data.seed import seed

        seed(os.environ["DATABASE_URL"])
        yield c
        c.execute("delete from desk_ticket")
        c.execute("delete from appointment")
        c.execute("delete from patient where auth_user_id is not null")


@pytest.fixture
def web(monkeypatch, db):
    monkeypatch.setenv("AUTH_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    auth_mod._cache.clear()
    auth_mod._patients.clear()
    ids = {}

    def fake_fetch(token):
        if not token.startswith("tok-"):
            raise auth_mod.ApiError(401, "unauthorized", "invalid or expired token")
        name = token[4:]
        return {
            "id": ids.setdefault(name, str(uuid.uuid4())),
            "email_confirmed_at": "2026-11-02T00:00:00Z",
            "user_metadata": {"full_name": name.title()},
            "app_metadata": {"role": "front_desk"} if name.startswith("staff-") else {},
        }

    monkeypatch.setattr(auth_mod, "_fetch_user", fake_fetch)
    client = TestClient(create_app(), raise_server_exceptions=False)
    client.ids = ids
    yield client
    auth_mod._cache.clear()
    auth_mod._patients.clear()


def h(name):
    return {"Authorization": f"Bearer tok-{name}"}


def patient_id(web, db, name):
    assert web.get("/me", headers=h(name)).status_code == 200  # creates the patient row
    return db.execute(
        "select patient_id from patient where auth_user_id = %s", (web.ids[name],)
    ).fetchone()[0]


def free_slot(db, past=False):
    cmp = "<" if past else ">"
    return db.execute(
        f"""select sl.slot_id from slot sl where sl.starts_at {cmp} now() {"" if past else "+ interval '2 days'"}
              and sl.capacity > 0 and not exists (select 1 from appointment a where a.slot_id = sl.slot_id)
            order by sl.starts_at {"desc" if past else ""} limit 1"""
    ).fetchone()[0]


def book(patient, slot):
    return PgRepo().book(
        patient_id=str(patient),
        slot_id=str(slot),
        idempotency_key=uuid.uuid4().hex,
        trace_id="t",
    )


def test_needs_a_signed_in_patient(web):
    assert web.get("/appointments").status_code == 401
    assert web.get("/appointments", headers=h("staff-meena")).status_code == 403


def test_a_new_patient_has_none(web):
    assert web.get("/appointments", headers=h("asha")).json() == {
        "upcoming": [],
        "past": [],
    }


def test_shows_my_booking_with_doctor_and_place_and_nothing_internal(web, db):
    asha = patient_id(web, db, "asha")
    book(asha, free_slot(db))
    r = web.get("/appointments", headers=h("asha")).json()
    assert r["past"] == []
    (a,) = r["upcoming"]
    assert set(a) == {"status", "start", "doctor", "specialty", "clinic"}
    assert a["status"] == "booked" and a["doctor"] and a["clinic"]


def test_never_shows_someone_elses_booking(web, db):
    asha, ravi = patient_id(web, db, "asha"), patient_id(web, db, "ravi")
    book(ravi, free_slot(db))
    assert web.get("/appointments", headers=h("asha")).json() == {
        "upcoming": [],
        "past": [],
    }
    assert len(web.get("/appointments", headers=h("ravi")).json()["upcoming"]) == 1
    assert asha != ravi


def test_cancelled_and_passed_bookings_are_in_the_past_list(web, db):
    asha = patient_id(web, db, "asha")
    book(asha, free_slot(db))
    db.execute(
        "update appointment set status = 'cancelled' where patient_id = %s", (asha,)
    )
    # a booking whose time has already gone, still marked booked
    db.execute(
        "insert into appointment (patient_id, slot_id, idempotency_key) values (%s, %s, %s)",
        (asha, free_slot(db, past=True), uuid.uuid4().hex),
    )
    r = web.get("/appointments", headers=h("asha")).json()
    assert r["upcoming"] == []
    assert sorted(a["status"] for a in r["past"]) == ["booked", "cancelled"]


def test_a_booking_the_front_desk_makes_for_me_shows_up(web, db):
    asha = patient_id(web, db, "asha")
    PgRepo().create_desk_ticket(
        kind="front_desk",
        patient_id=str(asha),
        reason="no_doctors",
        session_id="s1",
        trace_id="t",
    )
    (ticket,) = db.execute("select ticket_id from desk_ticket").fetchone()
    r = web.post(
        f"/desk/tickets/{ticket}/book",
        json={"slot_id": str(free_slot(db))},
        headers={**h("staff-meena"), "Idempotency-Key": uuid.uuid4().hex},
    )
    assert r.status_code == 200, r.text
    (a,) = web.get("/appointments", headers=h("asha")).json()["upcoming"]
    assert a["status"] == "booked" and a["doctor"] == r.json()["doctor"]
