"""Front desk queue and overrides (PRD E2-3). SQL and rules only; the HTTP layer is desk_api.py.

The desk sees demographics (name, phone), who is booked with whom and when, and why a patient was
escalated (codes only). It never sees what a patient typed or any record content. Every read of a
patient and every change is written to audit_event under the staff member's id, so "who saw this
record" has an answer.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import psycopg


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
                    {"name": r[7], "phone": r[8]} if r[1] == "emergency" and r[7] else None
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
