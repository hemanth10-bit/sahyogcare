"""Booking against the real schema. Needs the local database (skipped if unreachable). Seeds its own rows and removes them."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from services.scheduling.repo import (
    DB_URL,
    IdempotencyConflict,
    PgRepo,
    SlotUnavailable,
)


def _reachable() -> bool:
    try:
        with psycopg.connect(DB_URL, connect_timeout=2) as c:
            c.execute("select 1 from slot limit 1")
        return True
    except Exception:  # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(
    not _reachable(), reason="local database not running or not migrated"
)


@pytest.fixture()
def seeded():
    tag = uuid.uuid4().hex[:8]
    spec = f"testspec_{tag}"
    with psycopg.connect(DB_URL) as c:
        sid = c.execute(
            "insert into specialty (name) values (%s) returning specialty_id", (spec,)
        ).fetchone()[0]
        clinic = c.execute(
            "insert into clinic (name, city, kind) values ('Test Clinic', 'Testville', 'clinic') returning clinic_id"
        ).fetchone()[0]
        docs, slots = [], []
        for i in range(4):
            d = c.execute(
                "insert into doctor (specialty_id, clinic_id, name) values (%s, %s, %s) returning doctor_id",
                (sid, clinic, f"Dr Seed {tag} {i}"),
            ).fetchone()[0]
            docs.append(d)
            for j in range(2):
                slots.append(
                    c.execute(
                        "insert into slot (doctor_id, clinic_id, starts_at, capacity) values (%s, %s, now() + make_interval(hours => %s), 1) returning slot_id",
                        (d, clinic, 24 + i + j * 24),
                    ).fetchone()[0]
                )
        patients = [
            c.execute(
                "insert into patient (name) values (%s) returning patient_id",
                (f"Synthetic {tag} {i}",),
            ).fetchone()[0]
            for i in range(10)
        ]
        c.commit()
    yield {
        "spec": spec,
        "slots": [str(s) for s in slots],
        "patients": [str(p) for p in patients],
        "tag": tag,
    }
    with psycopg.connect(DB_URL) as c:
        c.execute(
            "delete from appointment where slot_id = any(%s)", ([s for s in slots],)
        )
        c.execute("delete from slot where slot_id = any(%s)", ([s for s in slots],))
        c.execute("delete from doctor where doctor_id = any(%s)", (docs,))
        c.execute("delete from clinic where clinic_id = %s", (clinic,))
        c.execute("delete from specialty where specialty_id = %s", (sid,))
        c.execute(
            "delete from patient where patient_id = any(%s)", ([p for p in patients],)
        )
        c.commit()


def test_shortlist_returns_three_doctors_with_free_slots(seeded):
    opts = PgRepo().find_candidates(seeded["spec"], limit=3)
    assert len(opts) == 3 and len({o.doctor_id for o in opts}) == 3
    assert [o.start for o in opts] == sorted(o.start for o in opts)


def test_book_audit_and_idempotent_replay(seeded):
    repo, p, slot = PgRepo(), seeded["patients"][0], seeded["slots"][0]
    b = repo.book(
        patient_id=p,
        slot_id=slot,
        idempotency_key=f"k-{seeded['tag']}",
        trace_id="tr-1",
    )
    again = repo.book(
        patient_id=p,
        slot_id=slot,
        idempotency_key=f"k-{seeded['tag']}",
        trace_id="tr-2",
    )
    assert again.booking_id == b.booking_id and again.replay
    with psycopg.connect(DB_URL) as c:
        assert (
            c.execute(
                "select count(*) from appointment where slot_id = %s", (slot,)
            ).fetchone()[0]
            == 1
        )
        assert (
            c.execute(
                "select count(*) from audit_event where record = %s",
                (f"appointment:{b.booking_id}",),
            ).fetchone()[0]
            == 1
        )
    with pytest.raises(IdempotencyConflict):
        repo.book(
            patient_id=seeded["patients"][1],
            slot_id=slot,
            idempotency_key=f"k-{seeded['tag']}",
            trace_id="x",
        )


def test_full_slot_is_unavailable_and_dropped_from_shortlist(seeded):
    repo, slot = PgRepo(), seeded["slots"][0]
    repo.book(
        patient_id=seeded["patients"][0],
        slot_id=slot,
        idempotency_key=f"a-{seeded['tag']}",
        trace_id="t",
    )
    with pytest.raises(SlotUnavailable):
        repo.book(
            patient_id=seeded["patients"][1],
            slot_id=slot,
            idempotency_key=f"b-{seeded['tag']}",
            trace_id="t",
        )
    assert slot not in {
        o.slot_id for o in repo.find_candidates(seeded["spec"], limit=10)
    }


def test_concurrent_bookers_one_winner(seeded):
    repo, slot = PgRepo(), seeded["slots"][1]

    def attempt(i):
        try:
            repo.book(
                patient_id=seeded["patients"][i],
                slot_id=slot,
                idempotency_key=f"race-{seeded['tag']}-{i}",
                trace_id="t",
            )
            return True
        except SlotUnavailable:
            return False

    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(attempt, range(8)))
    assert results.count(True) == 1


def test_emergency_ticket_is_idempotent_per_session(seeded):
    repo = PgRepo()
    t1 = repo.create_emergency_ticket(
        session_id=f"s-{seeded['tag']}", rule_ids=("chest_pain",), trace_id="t"
    )
    t2 = repo.create_emergency_ticket(
        session_id=f"s-{seeded['tag']}", rule_ids=("chest_pain",), trace_id="t"
    )
    assert t1 == t2
