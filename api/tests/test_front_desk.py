"""Front desk (PRD E2-3, ADR-17): who may use it, what it shows, and that overrides respect capacity."""

import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import auth as auth_mod
from api.app import create_app
from services.scheduling.repo import PgRepo, SlotUnavailable


@pytest.fixture
def db():
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        from data.seed import seed

        seed(
            os.environ["DATABASE_URL"]
        )  # idempotent: seeded synthetic patients, doctors and slots
        yield c
        c.execute("delete from desk_ticket")
        c.execute("delete from appointment")
        c.execute("delete from patient where auth_user_id is not null")


@pytest.fixture
def desk(monkeypatch, db):
    """Supabase mode with fake users: tok-staff-* are front desk (app_metadata), tok-spoof-* only claim it
    in user_metadata, everything else is a patient."""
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
        user = {
            "id": ids.setdefault(name, str(uuid.uuid4())),
            "email_confirmed_at": "2026-11-02T00:00:00Z",
            "user_metadata": {"full_name": name.title()},
            "app_metadata": {},
        }
        if name.startswith("staff-"):
            user["app_metadata"] = {"role": "front_desk"}
        if name.startswith("spoof-"):
            user["user_metadata"]["role"] = (
                "front_desk"  # a user can write this themselves
            )
        return user

    monkeypatch.setattr(auth_mod, "_fetch_user", fake_fetch)
    web = TestClient(create_app(), raise_server_exceptions=False)
    web.ids = ids
    yield web
    auth_mod._cache.clear()
    auth_mod._patients.clear()


def h(name, key=True):
    return {
        "Authorization": f"Bearer tok-{name}",
        **({"Idempotency-Key": uuid.uuid4().hex} if key else {}),
    }


def two_patients(db):
    return [
        r[0]
        for r in db.execute(
            "select patient_id from patient where synthetic order by name limit 2"
        )
    ]


def free_slots(db, n=2, capacity=None, same_specialty=True):
    """n future slots with room, same specialty, different doctors where possible."""
    q = """select sl.slot_id, d.specialty_id, sl.capacity from slot sl join doctor d using (doctor_id)
           where sl.starts_at > now() + interval '2 days'
             and sl.capacity > (select count(*) from appointment a where a.slot_id = sl.slot_id and a.status = 'booked')
             {cap}
           order by d.specialty_id, sl.starts_at limit 200"""
    rows = db.execute(
        q.format(cap=f"and sl.capacity = {capacity}" if capacity else "")
    ).fetchall()
    by_spec = {}
    for r in rows:
        by_spec.setdefault(r[1], []).append(r[0])
    spec = next(s for s, v in by_spec.items() if len(v) >= n)
    return by_spec[spec][:n], spec, by_spec


def book(db, patient, slot):
    return PgRepo().book(
        patient_id=str(patient),
        slot_id=str(slot),
        idempotency_key=uuid.uuid4().hex,
        trace_id="t",
    )


def test_only_front_desk_staff_may_use_the_desk(desk):
    assert desk.get("/desk/queue").status_code == 401
    assert (
        desk.get("/desk/queue", headers=h("asha")).status_code == 403
    )  # an ordinary patient
    assert (
        desk.get("/desk/queue", headers=h("spoof-eve")).status_code == 403
    )  # role claimed in user_metadata
    assert desk.get("/desk/queue", headers=h("staff-meena")).status_code == 200


def test_desk_needs_supabase_mode(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "stub")
    stub = auth_mod.issue_token(str(uuid.uuid4()))
    r = TestClient(create_app()).get(
        "/desk/queue", headers={"Authorization": f"Bearer {stub}"}
    )
    assert r.status_code == 403  # the passwordless stub can never reach the desk


def test_staff_are_not_patients(desk, db):
    me = desk.get("/me", headers=h("staff-meena")).json()
    assert me == {"name": "Staff-Meena", "role": "front_desk"}
    assert (
        desk.post(
            "/w2/ask", headers=h("staff-meena"), json={"question": "x"}
        ).status_code
        == 403
    )
    assert desk.get("/me", headers=h("asha")).json()["role"] == "patient"
    n = db.execute(
        "select count(*) from patient where auth_user_id = %s",
        (desk.ids["staff-meena"],),
    ).fetchone()[0]
    assert n == 0  # no patient row was ever created for the staff member


def test_queue_lists_escalations_and_bookings_with_demographics_only(desk, db):
    a, b = two_patients(db)
    repo = PgRepo()
    repo.create_desk_ticket(
        kind="front_desk",
        patient_id=str(a),
        reason="low_confidence",
        session_id="s1",
        trace_id="t",
    )
    repo.create_desk_ticket(
        kind="emergency",
        patient_id=str(b),
        reason="chest_pain",
        session_id="s2",
        trace_id="t",
    )
    (slot,), *_ = free_slots(db, 1)
    book(db, a, slot)
    q = desk.get("/desk/queue", headers=h("staff-meena")).json()
    assert [t["kind"] for t in q["tickets"]] == [
        "emergency",
        "front_desk",
    ]  # emergencies first
    assert (
        q["tickets"][0]["patient"]["patient_id"] == str(b)
        and q["tickets"][0]["reason"] == "chest_pain"
    )
    [bk] = [x for x in q["bookings"] if x["patient"]["patient_id"] == str(a)]
    assert (
        bk["status"] == "booked" and bk["doctor"] and bk["clinic"] and bk["specialty"]
    )
    flat = repr(q).lower()
    for forbidden in ("symptom", "transcript", "turns", "hemoglobin", "document"):
        assert forbidden not in flat  # no clinical content ever reaches the desk


def test_every_view_and_change_is_audited_under_the_staff_member(desk, db):
    a, b = two_patients(db)
    PgRepo().create_desk_ticket(
        kind="emergency",
        patient_id=str(b),
        reason="chest_pain",
        session_id="s9",
        trace_id="t",
    )
    (slot,), *_ = free_slots(db, 1)
    book(db, a, slot)
    desk.get("/desk/queue", headers=h("staff-meena"))
    staff = f"staff:{desk.ids['staff-meena']}"
    rows = db.execute(
        "select role, record from audit_event where actor = %s and purpose = 'desk_view_queue'",
        (staff,),
    ).fetchall()
    assert {f"patient:{a}", f"patient:{b}"} <= {
        r[1] for r in rows
    }  # one row per patient shown
    assert all(r[0] == "front_desk" for r in rows)


def test_cancel_frees_the_slot_and_is_idempotent(desk, db):
    a, b = two_patients(db)
    (slot,), *_ = free_slots(db, 1, capacity=1)
    bk = book(db, a, slot)
    with pytest.raises(SlotUnavailable):
        book(db, b, slot)  # full
    appt = bk.booking_id
    assert (
        desk.post(
            f"/desk/appointments/{appt}/cancel", headers=h("staff-meena", key=False)
        ).status_code
        == 400
    )
    r = desk.post(f"/desk/appointments/{appt}/cancel", headers=h("staff-meena"))
    assert r.status_code == 200 and r.json() == {"status": "cancelled"}
    assert desk.post(
        f"/desk/appointments/{appt}/cancel", headers=h("staff-meena")
    ).json() == {"status": "cancelled"}
    book(db, b, slot)  # capacity came back
    db.execute("update appointment set status = 'attended' where patient_id = %s", (b,))
    done = db.execute(
        "select appt_id from appointment where patient_id = %s", (b,)
    ).fetchone()[0]
    assert (
        desk.post(
            f"/desk/appointments/{done}/cancel", headers=h("staff-meena")
        ).status_code
        == 409
    )
    assert (
        desk.post(
            "/desk/appointments/not-a-uuid/cancel", headers=h("staff-meena")
        ).status_code
        == 404
    )
    audited = db.execute(
        "select count(*) from audit_event where purpose = 'desk_cancel_appointment' and record = %s",
        (f"appointment:{appt}",),
    ).fetchone()[0]
    assert audited == 1  # the idempotent retry did not write a second row


def test_reassign_moves_within_the_specialty_and_respects_capacity(desk, db):
    a, b = two_patients(db)
    (s1, s2, s3), spec, by_spec = free_slots(db, 3)
    other_spec_slot = next(v[0] for k, v in by_spec.items() if k != spec)
    appt = book(db, a, s1).booking_id
    alts = desk.get(
        f"/desk/appointments/{appt}/alternatives", headers=h("staff-meena", key=False)
    ).json()["slots"]
    ids = {x["slot_id"] for x in alts}
    assert alts and str(s1) not in ids and str(other_spec_slot) not in ids
    s2 = alts[0]["slot_id"]  # the desk picks from the list it was shown
    ok = desk.post(
        f"/desk/appointments/{appt}/reassign",
        headers=h("staff-meena"),
        json={"slot_id": str(s2)},
    )
    assert ok.status_code == 200
    assert str(
        db.execute(
            "select slot_id from appointment where appt_id = %s", (appt,)
        ).fetchone()[0]
    ) == str(s2)
    again = desk.post(
        f"/desk/appointments/{appt}/reassign",
        headers=h("staff-meena"),
        json={"slot_id": str(s2)},
    )
    assert again.status_code == 200  # already there: a retry
    wrong = desk.post(
        f"/desk/appointments/{appt}/reassign",
        headers=h("staff-meena"),
        json={"slot_id": str(other_spec_slot)},
    )
    assert wrong.status_code == 409 and "specialty" in wrong.json()["error"]["message"]
    cap = db.execute("select capacity from slot where slot_id = %s", (s3,)).fetchone()[
        0
    ]
    db.execute("update slot set capacity = 1 where slot_id = %s", (s3,))
    book(db, b, s3)  # now full
    full = desk.post(
        f"/desk/appointments/{appt}/reassign",
        headers=h("staff-meena"),
        json={"slot_id": str(s3)},
    )
    assert full.status_code == 409 and "full" in full.json()["error"]["message"]
    gone = desk.post(
        f"/desk/appointments/{appt}/reassign",
        headers=h("staff-meena"),
        json={"slot_id": str(uuid.uuid4())},
    )
    assert gone.status_code == 404
    db.execute(
        "update slot set capacity = %s where slot_id = %s", (cap, s3)
    )  # leave the seeded slot as found


def test_resolving_a_ticket_removes_it_from_the_queue_and_is_audited(desk, db):
    a, _ = two_patients(db)
    PgRepo().create_desk_ticket(
        kind="front_desk",
        patient_id=str(a),
        reason="low_confidence",
        session_id="s5",
        trace_id="t",
    )
    q = desk.get("/desk/queue", headers=h("staff-meena")).json()
    [t] = [x for x in q["tickets"] if x["patient"]["patient_id"] == str(a)]
    assert (
        desk.post(
            f"/desk/tickets/{t['ticket_id']}/resolve",
            headers=h("staff-meena", key=False),
        ).status_code
        == 400
    )
    assert (
        desk.post(
            f"/desk/tickets/{t['ticket_id']}/resolve", headers=h("staff-meena")
        ).status_code
        == 200
    )
    assert (
        desk.post(
            f"/desk/tickets/{t['ticket_id']}/resolve", headers=h("staff-rao")
        ).status_code
        == 200
    )  # a second desk user
    by = db.execute(
        "select status, resolved_by from desk_ticket where ticket_id = %s",
        (t["ticket_id"],),
    ).fetchone()
    assert by == (
        "resolved",
        f"staff:{desk.ids['staff-meena']}",
    )  # the first resolver, not overwritten
    q2 = desk.get("/desk/queue", headers=h("staff-meena")).json()
    assert t["ticket_id"] not in {x["ticket_id"] for x in q2["tickets"]}
    assert (
        desk.post(
            f"/desk/tickets/{uuid.uuid4()}/resolve", headers=h("staff-meena")
        ).status_code
        == 404
    )


# ---- patient details for an emergency (ADR-19 addendum) ----

DETAIL_KEYS = {
    "patient_id",
    "name",
    "phone",
    "dob",
    "age",
    "address",
    "emergency_contact",
}


@pytest.fixture
def people(db):
    """Synthetic patients created for one test and removed after it."""
    made = []

    def make(name, **cols):
        cols = {"name": name, "synthetic": True, **cols}
        pid = db.execute(
            f"insert into patient ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))}) returning patient_id",
            list(cols.values()),
        ).fetchone()[0]
        made.append(pid)
        return pid

    yield make
    for pid in made:
        db.execute("delete from desk_ticket where patient_id = %s", (pid,))
        db.execute("delete from appointment where patient_id = %s", (pid,))
        db.execute("delete from document where patient_id = %s", (pid,))
        db.execute("delete from patient where patient_id = %s", (pid,))


def full_patient(people):
    return people(
        "Desk Detail Asha",
        phone="+919876543210",
        dob="1990-04-12",
        address="12 Lake Road, Pune 411001",
        emergency_contact_name="Ravi Kumar",
        emergency_contact_phone="+919123456789",
    )


def raise_emergency(pid, session="d1"):
    PgRepo().create_desk_ticket(
        kind="emergency",
        patient_id=str(pid),
        reason="chest_pain",
        session_id=session,
        trace_id="t",
    )


def test_staff_open_everything_the_patient_entered_for_someone_in_the_queue(
    desk, db, people
):
    from datetime import date

    pid = full_patient(people)
    raise_emergency(pid)
    r = desk.get(f"/desk/patients/{pid}", headers=h("staff-meena"))
    assert r.status_code == 200
    d = r.json()
    today, born = date.today(), date(1990, 4, 12)
    age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    assert d == {
        "patient_id": str(pid),
        "name": "Desk Detail Asha",
        "phone": "+919876543210",
        "dob": "1990-04-12",
        "age": age,
        "address": "12 Lake Road, Pune 411001",
        "emergency_contact": {"name": "Ravi Kumar", "phone": "+919123456789"},
    }
    assert set(d) == DETAIL_KEYS


def test_nothing_from_reports_or_symptoms_can_appear(desk, db, people):
    pid = full_patient(people)
    raise_emergency(pid)
    doc = db.execute(
        "insert into document (patient_id, type, uri, synthetic) values (%s, 'report', 'upload:lab.pdf', true) returning doc_id",
        (pid,),
    ).fetchone()[0]
    vector = "[" + ",".join(["0"] * 1024) + "]"
    db.execute(
        "insert into doc_chunk (doc_id, patient_id, page, text, embedding) values (%s, %s, 1, %s, %s::vector)",
        (
            doc,
            pid,
            "Hemoglobin 9.9 secret-marker-zebra-quartz-77 diagnosis anaemia",
            vector,
        ),
    )
    raw = desk.get(f"/desk/patients/{pid}", headers=h("staff-meena")).text.lower()
    for forbidden in (
        "zebra",
        "hemoglobin",
        "anaemia",
        "diagnosis",
        "chest_pain",
        "lab.pdf",
        "document",
        "reason",
    ):
        assert forbidden not in raw
    assert (
        set(desk.get(f"/desk/patients/{pid}", headers=h("staff-meena")).json())
        == DETAIL_KEYS
    )


def test_missing_details_come_back_as_null_not_made_up(desk, db, people):
    pid = people("Desk Detail Bare")
    raise_emergency(pid)
    d = desk.get(f"/desk/patients/{pid}", headers=h("staff-meena")).json()
    assert (d["phone"], d["dob"], d["age"], d["address"], d["emergency_contact"]) == (
        None,
    ) * 5


def test_only_people_in_the_queue_can_be_opened(desk, db, people):
    stranger = full_patient(people)  # no ticket, no booking
    assert (
        desk.get(f"/desk/patients/{stranger}", headers=h("staff-meena")).status_code
        == 404
    )
    assert (
        desk.get(f"/desk/patients/{uuid.uuid4()}", headers=h("staff-meena")).status_code
        == 404
    )
    assert (
        desk.get("/desk/patients/not-a-uuid", headers=h("staff-meena")).status_code
        == 404
    )
    raise_emergency(stranger)
    assert (
        desk.get(f"/desk/patients/{stranger}", headers=h("staff-meena")).status_code
        == 200
    )


def test_resolving_the_ticket_closes_the_door(desk, db, people):
    pid = full_patient(people)
    raise_emergency(pid)
    [t] = [
        x
        for x in desk.get("/desk/queue", headers=h("staff-meena")).json()["tickets"]
        if x["patient"]["patient_id"] == str(pid)
    ]
    desk.post(f"/desk/tickets/{t['ticket_id']}/resolve", headers=h("staff-meena"))
    assert (
        desk.get(f"/desk/patients/{pid}", headers=h("staff-meena")).status_code == 404
    )


def test_a_patient_with_a_booking_in_the_queue_can_be_opened(desk, db, people):
    pid = full_patient(people)
    (slot,), *_ = free_slots(db, 1)
    book(db, pid, slot)
    assert (
        desk.get(f"/desk/patients/{pid}", headers=h("staff-meena")).status_code == 200
    )


def test_only_front_desk_staff_may_open_patient_details(desk, db, people):
    pid = full_patient(people)
    raise_emergency(pid)
    assert desk.get(f"/desk/patients/{pid}").status_code == 401
    assert (
        desk.get(f"/desk/patients/{pid}", headers=h("asha")).status_code == 403
    )  # a patient, even this one
    assert desk.get(f"/desk/patients/{pid}", headers=h("spoof-eve")).status_code == 403


def test_every_open_is_audited_and_a_refused_one_is_not(desk, db, people):
    pid = full_patient(people)
    stranger = people("Desk Detail Stranger")
    raise_emergency(pid)
    desk.get(f"/desk/patients/{pid}", headers=h("staff-meena"))
    desk.get(f"/desk/patients/{pid}", headers=h("staff-meena"))
    desk.get(f"/desk/patients/{stranger}", headers=h("staff-meena"))  # 404
    staff = (
        f"staff:{desk.ids['staff-meena']}"  # known once the first request has been made
    )
    rows = db.execute(
        "select role, record from audit_event where actor = %s and purpose = 'desk_view_patient_details'",
        (staff,),
    ).fetchall()
    assert sorted(rows) == [("front_desk", f"patient:{pid}")] * 2


# ---- booking on the patient's behalf from a front-desk card ----


def front_desk_card(people, name="Desk Detail Booker", kind="front_desk", session=None):
    pid = people(name, phone="+919876543210")
    PgRepo().create_desk_ticket(
        kind=kind,
        patient_id=str(pid),
        reason="patient_requested",
        session_id=session or uuid.uuid4().hex,
        trace_id="t",
    )
    return pid


def ticket_id_of(desk, pid):
    q = desk.get("/desk/queue", headers=h("staff-meena")).json()
    return next(
        t["ticket_id"] for t in q["tickets"] if t["patient"]["patient_id"] == str(pid)
    )


def specialty_name(db, specialty_id):
    return db.execute(
        "select name from specialty where specialty_id = %s", (specialty_id,)
    ).fetchone()[0]


def test_specialties_are_listed_for_staff_only(desk, db):
    r = desk.get("/desk/specialties", headers=h("staff-meena"))
    names = r.json()["specialties"]
    assert r.status_code == 200 and names == sorted(names) and len(names) >= 10
    assert desk.get("/desk/specialties", headers=h("asha")).status_code == 403
    assert desk.get("/desk/specialties").status_code == 401


def test_availability_lists_doctors_with_their_next_free_times(desk, db, people):
    pid = front_desk_card(people)
    tid = ticket_id_of(desk, pid)
    (_s1, _s2), spec, _ = free_slots(db, 2)
    r = desk.get(
        f"/desk/tickets/{tid}/availability",
        params={"specialty": specialty_name(db, spec)},
        headers=h("staff-meena"),
    )
    assert r.status_code == 200
    doctors = r.json()["doctors"]
    assert doctors and len(doctors) <= 8
    for d in doctors:
        assert set(d) == {"doctor_id", "name", "languages", "clinic", "slots"}
        starts = [s["starts_at"] for s in d["slots"]]
        assert 1 <= len(starts) <= 6 and starts == sorted(starts)
    firsts = [d["slots"][0]["starts_at"] for d in doctors]
    assert firsts == sorted(firsts)  # the doctor free soonest comes first


def test_availability_leaves_out_full_slots_and_ones_the_patient_already_holds(
    desk, db, people
):
    pid = front_desk_card(people)
    other = people("Desk Detail Other")
    tid = ticket_id_of(desk, pid)
    (held, full), spec, _ = free_slots(db, 2, capacity=1)
    book(db, pid, held)  # the patient already has this one
    book(db, other, full)  # and someone else has filled this one
    r = desk.get(
        f"/desk/tickets/{tid}/availability",
        params={"specialty": specialty_name(db, spec)},
        headers=h("staff-meena"),
    )
    offered = {s["slot_id"] for d in r.json()["doctors"] for s in d["slots"]}
    assert str(held) not in offered and str(full) not in offered


def test_availability_is_only_for_open_front_desk_requests(desk, db, people):
    pid = front_desk_card(people)
    tid = ticket_id_of(desk, pid)
    (_s,), spec, _ = free_slots(db, 1)
    name = specialty_name(db, spec)
    emergency = front_desk_card(people, name="Desk Detail Emergency", kind="emergency")
    etid = ticket_id_of(desk, emergency)
    assert (
        desk.get(
            f"/desk/tickets/{etid}/availability",
            params={"specialty": name},
            headers=h("staff-meena"),
        ).status_code
        == 409
    )
    assert (
        desk.get(
            f"/desk/tickets/{tid}/availability",
            params={"specialty": "no-such-specialty"},
            headers=h("staff-meena"),
        ).status_code
        == 404
    )
    assert (
        desk.get(
            f"/desk/tickets/{uuid.uuid4()}/availability",
            params={"specialty": name},
            headers=h("staff-meena"),
        ).status_code
        == 404
    )
    assert (
        desk.get(
            "/desk/tickets/nope/availability",
            params={"specialty": name},
            headers=h("staff-meena"),
        ).status_code
        == 404
    )
    assert (
        desk.get(
            f"/desk/tickets/{tid}/availability",
            params={"specialty": name},
            headers=h("asha"),
        ).status_code
        == 403
    )
    desk.post(f"/desk/tickets/{tid}/resolve", headers=h("staff-meena"))
    assert (
        desk.get(
            f"/desk/tickets/{tid}/availability",
            params={"specialty": name},
            headers=h("staff-meena"),
        ).status_code
        == 409
    )


def test_booking_from_the_card_books_for_the_patient_resolves_the_card_and_is_audited(
    desk, db, people
):
    from services.scheduling import notify

    pid = front_desk_card(people)
    tid = ticket_id_of(desk, pid)
    (slot,), *_ = free_slots(db, 1)
    r = desk.post(
        f"/desk/tickets/{tid}/book",
        json={"slot_id": str(slot)},
        headers=h("staff-meena"),
    )
    assert r.status_code == 200 and r.json()["status"] == "booked"
    appt = r.json()["appt_id"]
    row = db.execute(
        "select patient_id, slot_id, status from appointment where appt_id = %s",
        (appt,),
    ).fetchone()
    assert (str(row[0]), str(row[1]), row[2]) == (
        str(pid),
        str(slot),
        "booked",
    )  # the patient's, not the staff member's
    t = db.execute(
        "select status, resolved_by from desk_ticket where ticket_id = %s", (tid,)
    ).fetchone()
    assert t == ("resolved", f"staff:{desk.ids['staff-meena']}")
    q = desk.get("/desk/queue", headers=h("staff-meena")).json()
    assert tid not in {x["ticket_id"] for x in q["tickets"]}
    assert appt in {b["appt_id"] for b in q["bookings"]}
    audit = db.execute(
        "select role, actor from audit_event where purpose = 'desk_book_for_patient' and record = %s",
        (f"appointment:{appt}",),
    ).fetchall()
    assert audit == [("front_desk", f"staff:{desk.ids['staff-meena']}")]
    assert any(
        s["booking_id"] == appt for s in notify.SENT
    )  # the patient's confirmation message was sent


def test_booking_needs_a_key_and_a_retry_changes_nothing(desk, db, people):
    pid = front_desk_card(people)
    tid = ticket_id_of(desk, pid)
    (s1, s2), *_ = free_slots(db, 2)
    assert (
        desk.post(
            f"/desk/tickets/{tid}/book",
            json={"slot_id": str(s1)},
            headers=h("staff-meena", key=False),
        ).status_code
        == 400
    )
    first = desk.post(
        f"/desk/tickets/{tid}/book", json={"slot_id": str(s1)}, headers=h("staff-meena")
    ).json()
    again = desk.post(
        f"/desk/tickets/{tid}/book", json={"slot_id": str(s1)}, headers=h("staff-rao")
    ).json()
    assert first["appt_id"] == again["appt_id"]
    assert (
        db.execute(
            "select count(*) from appointment where patient_id = %s", (pid,)
        ).fetchone()[0]
        == 1
    )
    other = desk.post(
        f"/desk/tickets/{tid}/book", json={"slot_id": str(s2)}, headers=h("staff-meena")
    )
    assert (
        other.status_code == 409 and "Move" in other.json()["error"]["message"]
    )  # changing it is the booking's Move


def test_booking_refuses_full_past_unknown_and_double_booked_slots_and_books_nothing(
    desk, db, people
):
    pid = front_desk_card(people)
    other = people("Desk Detail Other")
    tid = ticket_id_of(desk, pid)
    (full, past, held), *_ = free_slots(db, 3, capacity=1)
    book(db, other, full)
    # edits to seeded slots are undone in `finally`: the next test re-seeds, and a moved slot would collide with it
    before = db.execute(
        "select starts_at from slot where slot_id = %s", (past,)
    ).fetchone()[0]
    try:
        db.execute(
            "update slot set starts_at = now() - interval '1 hour' where slot_id = %s",
            (past,),
        )
        db.execute(
            "update slot set capacity = 2 where slot_id = %s", (held,)
        )  # room left, but this patient already has a place
        book(db, pid, held)
        cases = [
            (full, "full"),
            (past, "past"),
            (held, "already holds"),
            (uuid.uuid4(), "not found"),
        ]
        for slot, fragment in cases:
            r = desk.post(
                f"/desk/tickets/{tid}/book",
                json={"slot_id": str(slot)},
                headers=h("staff-meena"),
            )
            assert (
                r.status_code in (404, 409)
                and fragment in r.json()["error"]["message"].lower()
            ), (slot, r.text)
        assert (
            db.execute(
                "select status from desk_ticket where ticket_id = %s", (tid,)
            ).fetchone()[0]
            == "open"
        )
        key = f"desk-ticket:{tid}"
        assert (
            db.execute(
                "select count(*) from appointment where idempotency_key = %s", (key,)
            ).fetchone()[0]
            == 0
        )
    finally:
        db.execute("update slot set starts_at = %s where slot_id = %s", (before, past))
        db.execute("update slot set capacity = 1 where slot_id = %s", (held,))


def test_an_emergency_card_cannot_be_booked_and_only_staff_may_book(desk, db, people):
    emergency = front_desk_card(people, name="Desk Detail Emergency", kind="emergency")
    ok = front_desk_card(people)
    etid, tid = ticket_id_of(desk, emergency), ticket_id_of(desk, ok)
    (slot,), *_ = free_slots(db, 1)
    assert (
        desk.post(
            f"/desk/tickets/{etid}/book",
            json={"slot_id": str(slot)},
            headers=h("staff-meena"),
        ).status_code
        == 409
    )
    assert (
        desk.post(
            f"/desk/tickets/{tid}/book", json={"slot_id": str(slot)}, headers=h("asha")
        ).status_code
        == 403
    )
    assert (
        desk.post(
            f"/desk/tickets/{tid}/book",
            json={"slot_id": str(slot)},
            headers={"Idempotency-Key": "x"},
        ).status_code
        == 401
    )
    assert (
        desk.post(
            f"/desk/tickets/{uuid.uuid4()}/book",
            json={"slot_id": str(slot)},
            headers=h("staff-meena"),
        ).status_code
        == 404
    )


def test_two_staff_booking_the_same_card_at_once_make_one_appointment(desk, db, people):
    import threading

    pid = front_desk_card(people)
    tid = ticket_id_of(desk, pid)
    (slot,), *_ = free_slots(db, 1)
    codes = []

    def go(who):
        codes.append(
            desk.post(
                f"/desk/tickets/{tid}/book", json={"slot_id": str(slot)}, headers=h(who)
            ).status_code
        )

    threads = [
        threading.Thread(target=go, args=(f"staff-{n}",)) for n in ("a", "b", "c", "d")
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert set(codes) <= {200, 409} and codes.count(200) >= 1
    assert (
        db.execute(
            "select count(*) from appointment where patient_id = %s", (pid,)
        ).fetchone()[0]
        == 1
    )
