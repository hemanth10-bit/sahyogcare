"""Front desk queue and overrides (PRD E2-3). SQL and rules only; the HTTP layer is desk_api.py.

The queue list shows name, phone, doctor, clinic, time, status and a reason code, and the emergency
contact on emergency cards. Address and date of birth appear only when a person in the queue is opened
(`patient_details`), which is audited. The desk never sees what a patient typed to the assistant or any
record content. Every read of a patient and every change is written to audit_event under the staff
member's id, so "who saw this record" has an answer.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import psycopg

log = logging.getLogger("sahyog.desk")


class DeskError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def _audit(c, staff_id: str, purpose: str, record: str, trace_id: str) -> None:
    c.execute(
        "insert into audit_event (actor, role, purpose, record, trace_id) values (%s, 'front_desk', %s, %s, %s)",
        (f"staff:{staff_id}", purpose, record, trace_id),
    )


def _iso(v: datetime) -> str:
    return v.isoformat()


def queue(c, staff_id: str, trace_id: str) -> dict[str, Any]:
    tickets = c.execute(
        """select t.ticket_id, t.kind, t.reason, t.created_at, p.patient_id, p.name, p.phone,
                  p.emergency_contact_name, p.emergency_contact_phone
           from desk_ticket t join patient p on p.patient_id = t.patient_id
           where t.status = 'open'
           order by (t.kind = 'emergency') desc, t.created_at limit 100"""
    ).fetchall()
    bookings = c.execute(
        """select a.appt_id, a.status, a.created_at, sl.starts_at, d.name, s.name, cl.name,
                  p.patient_id, p.name, p.phone
           from appointment a
           join slot sl on sl.slot_id = a.slot_id
           join doctor d on d.doctor_id = sl.doctor_id
           join specialty s on s.specialty_id = d.specialty_id
           join clinic cl on cl.clinic_id = sl.clinic_id
           join patient p on p.patient_id = a.patient_id
           where sl.starts_at >= now() - interval '1 day'
           order by sl.starts_at, a.created_at limit 200"""
    ).fetchall()
    seen = {str(r[4]) for r in tickets} | {str(r[7]) for r in bookings}
    for pid in sorted(seen):  # one audit row per patient shown
        _audit(c, staff_id, "desk_view_queue", f"patient:{pid}", trace_id)
    return {
        "tickets": [
            {
                "ticket_id": str(r[0]),
                "kind": r[1],
                "reason": r[2],
                "created_at": _iso(r[3]),
                "patient": {"patient_id": str(r[4]), "name": r[5], "phone": r[6]},
                # someone to try if the patient does not answer: shown on emergencies only
                "emergency_contact": (
                    {"name": r[7], "phone": r[8]}
                    if r[1] == "emergency" and r[7]
                    else None
                ),
            }
            for r in tickets
        ],
        "bookings": [
            {
                "appt_id": str(r[0]),
                "status": r[1],
                "created_at": _iso(r[2]),
                "starts_at": _iso(r[3]),
                "doctor": r[4],
                "specialty": r[5],
                "clinic": r[6],
                "patient": {"patient_id": str(r[7]), "name": r[8], "phone": r[9]},
            }
            for r in bookings
        ],
    }


def resolve_ticket(c, ticket_id: str, staff_id: str, trace_id: str) -> None:
    with c.transaction():
        row = c.execute(
            "select status from desk_ticket where ticket_id = %s for update",
            (ticket_id,),
        ).fetchone()
        if row is None:
            raise DeskError(404, "not_found", "Ticket not found.")
        if row[0] == "resolved":  # a retry or a second desk user: nothing more to do
            return
        c.execute(
            "update desk_ticket set status = 'resolved', resolved_at = now(), resolved_by = %s where ticket_id = %s",
            (f"staff:{staff_id}", ticket_id),
        )
        _audit(c, staff_id, "desk_resolve_ticket", f"ticket:{ticket_id}", trace_id)


def cancel(c, appt_id: str, staff_id: str, trace_id: str) -> str:
    with c.transaction():
        row = c.execute(
            "select status from appointment where appt_id = %s for update", (appt_id,)
        ).fetchone()
        if row is None:
            raise DeskError(404, "not_found", "Appointment not found.")
        if row[0] == "cancelled":
            return "cancelled"
        if row[0] != "booked":
            raise DeskError(
                409, "conflict", "Only a booked appointment can be cancelled."
            )
        c.execute(
            "update appointment set status = 'cancelled' where appt_id = %s", (appt_id,)
        )
        _audit(
            c, staff_id, "desk_cancel_appointment", f"appointment:{appt_id}", trace_id
        )
    return "cancelled"


def patient_details(c, patient_id: str, staff_id: str, trace_id: str) -> dict[str, Any]:
    """Everything the patient entered about themselves, for sending help in an emergency.

    Only patients who are in the queue (an open escalation, or a booking in the queue window) can be
    opened, so staff cannot browse arbitrary patients; anyone else is "not found". The query reads the
    patient row and nothing else: no reports, no symptoms, no conversation. Each open is audited.
    """
    row = c.execute(
        """select p.patient_id, p.name, p.phone, p.dob, p.address,
                  p.emergency_contact_name, p.emergency_contact_phone,
                  case when p.dob is null then null else date_part('year', age(p.dob))::int end
           from patient p
           where p.patient_id = %s
             and (exists (select 1 from desk_ticket t where t.patient_id = p.patient_id and t.status = 'open')
                  or exists (select 1 from appointment a join slot sl on sl.slot_id = a.slot_id
                             where a.patient_id = p.patient_id and sl.starts_at >= now() - interval '1 day'))""",
        (patient_id,),
    ).fetchone()
    if row is None:
        raise DeskError(404, "not_found", "Patient not found.")
    _audit(c, staff_id, "desk_view_patient_details", f"patient:{patient_id}", trace_id)
    return {
        "patient_id": str(row[0]),
        "name": row[1],
        "phone": row[2],
        "dob": row[3].isoformat() if row[3] else None,
        "age": row[7],
        "address": row[4],
        "emergency_contact": {"name": row[5], "phone": row[6]} if row[5] else None,
    }


def specialties(c) -> list[str]:
    return [
        r[0] for r in c.execute("select name from specialty order by name").fetchall()
    ]


def _open_front_desk_ticket(
    c, ticket_id: str, *, lock: bool = False
) -> tuple[str, Any]:
    """(status, patient_id) of a front-desk request; 404 unknown, 409 for an emergency (those are for
    dispatch and a call, not for an appointment)."""
    row = c.execute(
        "select status, kind, patient_id from desk_ticket where ticket_id = %s"
        + (" for update" if lock else ""),
        (ticket_id,),
    ).fetchone()
    if row is None:
        raise DeskError(404, "not_found", "Ticket not found.")
    if row[1] != "front_desk":
        raise DeskError(
            409, "conflict", "Only a request for the front desk can be booked here."
        )
    return row[0], row[2]


def availability(
    c, ticket_id: str, specialty: str, staff_id: str, trace_id: str
) -> list[dict]:
    """Doctors in one specialty with their next free times, for booking on this patient's behalf."""
    status, patient_id = _open_front_desk_ticket(c, ticket_id)
    if status == "resolved":
        raise DeskError(409, "conflict", "This request was already handled.")
    spec = c.execute(
        "select specialty_id from specialty where name = %s", (specialty,)
    ).fetchone()
    if spec is None:
        raise DeskError(404, "not_found", "Unknown specialty.")
    rows = c.execute(
        """select doctor_id, name, languages, clinic, slot_id, starts_at from (
             select d.doctor_id, d.name, d.languages, cl.name as clinic, sl.slot_id, sl.starts_at,
                    row_number() over (partition by d.doctor_id order by sl.starts_at) as rn
             from doctor d
             join slot sl on sl.doctor_id = d.doctor_id
             join clinic cl on cl.clinic_id = sl.clinic_id
             where d.specialty_id = %s and sl.starts_at > now()
               and sl.capacity > (select count(*) from appointment a where a.slot_id = sl.slot_id and a.status = 'booked')
               and not exists (select 1 from appointment y
                               where y.patient_id = %s and y.slot_id = sl.slot_id and y.status = 'booked')
           ) t where rn <= 6 order by starts_at""",
        (spec[0], patient_id),
    ).fetchall()
    doctors: dict[
        str, dict
    ] = {}  # insertion order = doctors by their earliest free time
    for r in rows:
        d = doctors.setdefault(
            str(r[0]),
            {
                "doctor_id": str(r[0]),
                "name": r[1],
                "languages": list(r[2] or []),
                "clinic": r[3],
                "slots": [],
            },
        )
        d["slots"].append({"slot_id": str(r[4]), "starts_at": _iso(r[5])})
    _audit(c, staff_id, "desk_view_availability", f"ticket:{ticket_id}", trace_id)
    return list(doctors.values())[:8]


def book_for_ticket(
    c, ticket_id: str, slot_id: str, staff_id: str, trace_id: str
) -> dict[str, Any]:
    """Book the chosen slot for the patient behind a front-desk request, and close the request.

    One booking per request (the appointment's idempotency key is derived from the ticket), same capacity
    rules as the patient's own booking (row lock, count under it), audited under the staff member.
    """
    key = f"desk-ticket:{ticket_id}"
    try:
        with c.transaction():
            status, patient_id = _open_front_desk_ticket(c, ticket_id, lock=True)
            prior = c.execute(
                """select a.appt_id, a.slot_id, d.name, sl.starts_at from appointment a
                   join slot sl on sl.slot_id = a.slot_id join doctor d on d.doctor_id = sl.doctor_id
                   where a.idempotency_key = %s""",
                (key,),
            ).fetchone()
            if prior is not None:
                if str(prior[1]) != str(slot_id):
                    raise DeskError(
                        409,
                        "conflict",
                        "This request already has a booking. Use Move on the booking to change it.",
                    )
                return {
                    "status": "booked",
                    "appt_id": str(prior[0]),
                    "doctor": prior[2],
                    "starts_at": _iso(prior[3]),
                }
            if status == "resolved":
                raise DeskError(409, "conflict", "This request was already handled.")
            slot = c.execute(
                """select sl.capacity, sl.starts_at, d.name from slot sl join doctor d on d.doctor_id = sl.doctor_id
                   where sl.slot_id = %s for update of sl""",
                (slot_id,),
            ).fetchone()
            if slot is None:
                raise DeskError(404, "not_found", "Slot not found.")
            if slot[1] <= datetime.now(slot[1].tzinfo):
                raise DeskError(409, "conflict", "That slot is in the past.")
            taken = c.execute(
                "select count(*) from appointment where slot_id = %s and status = 'booked'",
                (slot_id,),
            ).fetchone()[0]
            if taken >= slot[0]:
                raise DeskError(409, "conflict", "That slot is full.")
            appt_id = c.execute(
                "insert into appointment (patient_id, slot_id, idempotency_key) values (%s, %s, %s) returning appt_id",
                (patient_id, slot_id, key),
            ).fetchone()[0]
            c.execute(
                "update desk_ticket set status = 'resolved', resolved_at = now(), resolved_by = %s where ticket_id = %s",
                (f"staff:{staff_id}", ticket_id),
            )
            _audit(
                c, staff_id, "desk_book_for_patient", f"appointment:{appt_id}", trace_id
            )
    except psycopg.errors.UniqueViolation:
        raise DeskError(
            409, "conflict", "The patient already holds that slot."
        ) from None
    try:  # the same confirmation message a self-booked appointment sends (a mock gateway today)
        from . import notify

        notify.send_booking_sms(booking_id=str(appt_id), trace_id=trace_id)
    except Exception:  # noqa: BLE001  # a message failure must not undo a booking; no identified data in the log
        log.error("booking confirmation message failed trace=%s", trace_id)
    return {
        "status": "booked",
        "appt_id": str(appt_id),
        "doctor": slot[2],
        "starts_at": _iso(slot[1]),
    }


def alternatives(c, appt_id: str, staff_id: str, trace_id: str) -> list[dict]:
    cur = c.execute(
        """select a.patient_id, a.slot_id, d.specialty_id
           from appointment a join slot sl on sl.slot_id = a.slot_id
           join doctor d on d.doctor_id = sl.doctor_id where a.appt_id = %s""",
        (appt_id,),
    ).fetchone()
    if cur is None:
        raise DeskError(404, "not_found", "Appointment not found.")
    patient_id, slot_id, specialty_id = cur
    rows = c.execute(
        """select sl.slot_id, d.name, cl.name, sl.starts_at
           from slot sl join doctor d on d.doctor_id = sl.doctor_id join clinic cl on cl.clinic_id = sl.clinic_id
           where d.specialty_id = %s and sl.slot_id <> %s and sl.starts_at > now()
             and sl.capacity > (select count(*) from appointment x where x.slot_id = sl.slot_id and x.status = 'booked')
             and not exists (select 1 from appointment y
                             where y.patient_id = %s and y.slot_id = sl.slot_id and y.status = 'booked')
           order by sl.starts_at limit 10""",
        (specialty_id, slot_id, patient_id),
    ).fetchall()
    _audit(c, staff_id, "desk_view_alternatives", f"appointment:{appt_id}", trace_id)
    return [
        {"slot_id": str(r[0]), "doctor": r[1], "clinic": r[2], "starts_at": _iso(r[3])}
        for r in rows
    ]


def reassign(c, appt_id: str, slot_id: str, staff_id: str, trace_id: str) -> None:
    try:
        with c.transaction():
            appt = c.execute(
                """select a.status, a.slot_id, d.specialty_id
                   from appointment a join slot sl on sl.slot_id = a.slot_id
                   join doctor d on d.doctor_id = sl.doctor_id
                   where a.appt_id = %s for update of a""",
                (appt_id,),
            ).fetchone()
            if appt is None:
                raise DeskError(404, "not_found", "Appointment not found.")
            if appt[0] != "booked":
                raise DeskError(
                    409, "conflict", "Only a booked appointment can be moved."
                )
            if str(appt[1]) == str(slot_id):
                return  # already there: a retry
            # row lock on the target slot serialises movers and patients booking it; the count is then race-free
            new = c.execute(
                """select sl.capacity, sl.starts_at, d.specialty_id
                   from slot sl join doctor d on d.doctor_id = sl.doctor_id
                   where sl.slot_id = %s for update of sl""",
                (slot_id,),
            ).fetchone()
            if new is None:
                raise DeskError(404, "not_found", "Slot not found.")
            if new[2] != appt[2]:
                raise DeskError(
                    409, "conflict", "That slot is for a different specialty."
                )
            if new[1] <= datetime.now(new[1].tzinfo):
                raise DeskError(409, "conflict", "That slot is in the past.")
            taken = c.execute(
                "select count(*) from appointment where slot_id = %s and status = 'booked'",
                (slot_id,),
            ).fetchone()[0]
            if taken >= new[0]:
                raise DeskError(409, "conflict", "That slot is full.")
            c.execute(
                "update appointment set slot_id = %s where appt_id = %s",
                (slot_id, appt_id),
            )
            _audit(
                c,
                staff_id,
                "desk_reassign_appointment",
                f"appointment:{appt_id}",
                trace_id,
            )
    except psycopg.errors.UniqueViolation:
        raise DeskError(
            409, "conflict", "The patient already holds that slot."
        ) from None
