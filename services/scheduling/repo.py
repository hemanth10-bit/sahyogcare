"""Data access for W1: doctor/slot shortlist, booking transaction, emergency ticket, audit.

Two implementations of one interface: `PgRepo` (real SQL, used in production and the seeded-DB tests) and
`MemRepo` (same semantics in memory, used by unit tests and the no-database eval fallback).
Assumption about Lane 2's seed: `specialty.name` holds the language-agnostic slug.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

DB_URL = os.environ.get(
    "DATABASE_URL", "postgresql://sahyog:sahyog@localhost:5432/sahyog"
)


class SlotUnavailable(Exception):
    """The slot is full, gone, or not bookable by this patient. Caller re-offers alternatives."""


class IdempotencyConflict(Exception):
    """The key was already used for a different patient or slot."""


@dataclass(frozen=True)
class Option:
    doctor_id: str
    name: str
    specialty: str
    clinic: str
    slot_id: str
    start: str  # ISO 8601
    languages: tuple[str, ...] = ()

    def public(self) -> dict:
        return {
            "doctor_id": self.doctor_id,
            "name": self.name,
            "specialty": self.specialty,
            "clinic": self.clinic,
            "slot_id": self.slot_id,
            "start": self.start,
        }


@dataclass(frozen=True)
class Booking:
    booking_id: str
    doctor: str
    start: str
    slot_id: str
    replay: bool = False


class Repo(Protocol):
    def find_candidates(
        self, specialty: str, *, limit: int = 3, exclude_slot_ids: tuple[str, ...] = ()
    ) -> list[Option]: ...
    def book(
        self, *, patient_id: str, slot_id: str, idempotency_key: str, trace_id: str
    ) -> Booking: ...
    def get_booking_by_key(
        self, *, patient_id: str, idempotency_key: str
    ) -> Booking | None: ...
    def create_emergency_ticket(
        self, *, session_id: str, rule_ids: tuple[str, ...], trace_id: str
    ) -> str: ...
    def create_desk_ticket(
        self,
        *,
        kind: str,
        patient_id: str,
        reason: str,
        session_id: str,
        trace_id: str,
    ) -> None: ...


def _session_key(session_id: str) -> str:
    # hash, not the raw id, for the same reason as _ticket_record
    return hashlib.sha256(session_id.encode()).hexdigest()[:16]


def _ticket_record(session_id: str) -> str:
    # hash, not the raw id: the audit table must never carry anything a person typed
    return "emergency_ticket:" + hashlib.sha256(session_id.encode()).hexdigest()[:16]


@contextlib.contextmanager
def _conn() -> Iterator:
    """Use Lane 1/2's `services.agent.db.conn` when present; otherwise connect straight from DATABASE_URL."""
    try:
        from services.agent.db import conn as shared_conn  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001
        shared_conn = None
    if shared_conn is not None:
        from psycopg.rows import tuple_row

        with shared_conn() as c:
            c.row_factory = tuple_row  # shared helper yields dict rows; this module indexes tuples
            yield c
        return
    import psycopg

    with psycopg.connect(DB_URL) as c:
        yield c


class PgRepo:
    def find_candidates(
        self, specialty: str, *, limit: int = 3, exclude_slot_ids: tuple[str, ...] = ()
    ) -> list[Option]:
        # one row per doctor: their earliest slot that still has capacity. Order by that slot, so the patient sees next-free first.
        sql = """
            select d.doctor_id, d.name, s.name, c.name, sl.slot_id, sl.starts_at, d.languages
            from doctor d
            join specialty s on s.specialty_id = d.specialty_id
            join clinic c on c.clinic_id = d.clinic_id
            join lateral (
                select sl.slot_id, sl.starts_at from slot sl
                where sl.doctor_id = d.doctor_id and sl.starts_at > now()
                  and sl.slot_id <> all(%s::uuid[])
                  and sl.capacity > (select count(*) from appointment a where a.slot_id = sl.slot_id and a.status = 'booked')
                order by sl.starts_at limit 1
            ) sl on true
            where s.name = %s
            order by sl.starts_at, d.name
            limit %s
        """
        with _conn() as c:
            rows = c.execute(sql, (list(exclude_slot_ids), specialty, limit)).fetchall()
        return [
            Option(
                str(r[0]),
                r[1],
                r[2],
                r[3],
                str(r[4]),
                r[5].isoformat(),
                tuple(r[6] or ()),
            )
            for r in rows
        ]

    def get_booking_by_key(
        self, *, patient_id: str, idempotency_key: str
    ) -> Booking | None:
        with _conn() as c:
            return self._by_key(c, patient_id, idempotency_key)

    @staticmethod
    def _by_key(c, patient_id: str, key: str) -> Booking | None:
        row = c.execute(
            """select a.appt_id, d.name, sl.starts_at, sl.slot_id, a.patient_id
               from appointment a join slot sl on sl.slot_id = a.slot_id join doctor d on d.doctor_id = sl.doctor_id
               where a.idempotency_key = %s""",
            (key,),
        ).fetchone()
        if row is None:
            return None
        if str(row[4]) != str(patient_id):
            raise IdempotencyConflict("key belongs to another patient")
        return Booking(
            str(row[0]), row[1], row[2].isoformat(), str(row[3]), replay=True
        )

    def book(
        self, *, patient_id: str, slot_id: str, idempotency_key: str, trace_id: str
    ) -> Booking:
        import psycopg

        with _conn() as c:
            try:
                with c.transaction():
                    # row lock serialises concurrent bookers of the same slot; the capacity count below is then race-free
                    slot = c.execute(
                        """select sl.capacity, sl.starts_at, d.name from slot sl join doctor d on d.doctor_id = sl.doctor_id
                           where sl.slot_id = %s for update of sl""",
                        (slot_id,),
                    ).fetchone()
                    if slot is None:
                        raise SlotUnavailable("no such slot")
                    prior = self._by_key(c, patient_id, idempotency_key)
                    if prior is not None:
                        if prior.slot_id != str(slot_id):
                            raise IdempotencyConflict(
                                "key already used for a different slot"
                            )
                        return prior
                    if slot[1] <= datetime.now(UTC):
                        raise SlotUnavailable("slot is in the past")
                    taken = c.execute(
                        "select count(*) from appointment where slot_id = %s and status = 'booked'",
                        (slot_id,),
                    ).fetchone()[0]
                    if taken >= slot[0]:
                        raise SlotUnavailable("slot is full")
                    appt_id = c.execute(
                        "insert into appointment (patient_id, slot_id, idempotency_key) values (%s, %s, %s) returning appt_id",
                        (patient_id, slot_id, idempotency_key),
                    ).fetchone()[0]
                    c.execute(
                        "insert into audit_event (actor, role, purpose, record, trace_id) values (%s, 'patient', 'w1_booking', %s, %s)",
                        (str(patient_id), f"appointment:{appt_id}", trace_id),
                    )
                    return Booking(
                        str(appt_id), slot[2], slot[1].isoformat(), str(slot_id)
                    )
            except psycopg.errors.UniqueViolation as e:
                # same patient already holds this slot (partial unique index), or a racing replay of the same key
                prior = self._by_key(c, patient_id, idempotency_key)
                if prior is not None and prior.slot_id == str(slot_id):
                    return prior
                raise SlotUnavailable("slot already held by this patient") from e

    def create_emergency_ticket(
        self, *, session_id: str, rule_ids: tuple[str, ...], trace_id: str
    ) -> str:
        # No ticket table in migration 0001; the audit trail is the ticket for now (open issue for Lane 2).
        record = _ticket_record(session_id)
        with _conn() as c, c.transaction():
            row = c.execute(
                "select audit_id from audit_event where record = %s limit 1", (record,)
            ).fetchone()
            if row is None:
                row = c.execute(
                    "insert into audit_event (actor, role, purpose, record, trace_id) values ('w1-redflag', 'system', %s, %s, %s) returning audit_id",
                    ("emergency_desk_ticket:" + ",".join(rule_ids), record, trace_id),
                ).fetchone()
            return f"{record}#{row[0]}"

    def create_desk_ticket(
        self,
        *,
        kind: str,
        patient_id: str,
        reason: str,
        session_id: str,
        trace_id: str,
    ) -> None:
        with _conn() as c, c.transaction():
            c.execute(
                "insert into desk_ticket (kind, patient_id, reason, session_key, trace_id)"
                " values (%s, %s, %s, %s, %s) on conflict (kind, session_key) do nothing",
                (kind, patient_id, reason, _session_key(session_id), trace_id),
            )

    def create_synthetic_patient(self, name: str = "Eval Patient") -> str:
        with _conn() as c, c.transaction():
            return str(
                c.execute(
                    "insert into patient (name, synthetic) values (%s, true) returning patient_id",
                    (name,),
                ).fetchone()[0]
            )

    def reachable_with_doctors(self) -> bool:
        try:
            with _conn() as c:
                return c.execute("select count(*) from doctor").fetchone()[0] > 0
        except Exception:  # noqa: BLE001
            return False


@dataclass
class MemRepo:
    """In-memory twin of PgRepo, same rules. Synthetic doctors for every slug passed in."""

    specialties: tuple[str, ...] = ()
    doctors_per_specialty: int = 4
    capacity: int = 1
    doctors: dict[str, dict] = field(default_factory=dict)
    slots: dict[str, dict] = field(default_factory=dict)
    appts: dict[str, dict] = field(default_factory=dict)
    audit: list[dict] = field(default_factory=list)
    tickets: list[dict] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        base = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(
            days=1
        )
        for sp in self.specialties:
            for i in range(self.doctors_per_specialty):
                did = str(uuid.uuid4())
                self.doctors[did] = {
                    "name": f"Dr Test {sp[:4]} {i + 1}",
                    "specialty": sp,
                    "clinic": "Sahyog Test Hospital",
                }
                for j in range(3):
                    sid = str(uuid.uuid4())
                    self.slots[sid] = {
                        "doctor_id": did,
                        "starts_at": base + timedelta(hours=i + j * 24),
                        "capacity": self.capacity,
                    }

    def _taken(self, slot_id: str) -> int:
        return sum(
            1
            for a in self.appts.values()
            if a["slot_id"] == slot_id and a["status"] == "booked"
        )

    def find_candidates(self, specialty, *, limit=3, exclude_slot_ids=()):
        out = []
        for did, d in self.doctors.items():
            if d["specialty"] != specialty:
                continue
            free = sorted(
                (s["starts_at"], sid)
                for sid, s in self.slots.items()
                if s["doctor_id"] == did
                and sid not in exclude_slot_ids
                and s["capacity"] > self._taken(sid)
            )
            if free:
                out.append(
                    (
                        free[0][0],
                        Option(
                            did,
                            d["name"],
                            specialty,
                            d["clinic"],
                            free[0][1],
                            free[0][0].isoformat(),
                        ),
                    )
                )
        return [o for _, o in sorted(out, key=lambda t: (t[0], t[1].name))[:limit]]

    def get_booking_by_key(self, *, patient_id, idempotency_key):
        for aid, a in self.appts.items():
            if a["key"] == idempotency_key:
                if a["patient_id"] != patient_id:
                    raise IdempotencyConflict("key belongs to another patient")
                return self._booking(aid, replay=True)
        return None

    def _booking(self, aid: str, replay: bool = False) -> Booking:
        a = self.appts[aid]
        s = self.slots[a["slot_id"]]
        return Booking(
            aid,
            self.doctors[s["doctor_id"]]["name"],
            s["starts_at"].isoformat(),
            a["slot_id"],
            replay,
        )

    def book(self, *, patient_id, slot_id, idempotency_key, trace_id):
        with self._lock:
            if slot_id not in self.slots:
                raise SlotUnavailable("no such slot")
            prior = self.get_booking_by_key(
                patient_id=patient_id, idempotency_key=idempotency_key
            )
            if prior is not None:
                if prior.slot_id != slot_id:
                    raise IdempotencyConflict("key already used for a different slot")
                return prior
            if self._taken(slot_id) >= self.slots[slot_id]["capacity"]:
                raise SlotUnavailable("slot is full")
            if any(
                a["patient_id"] == patient_id
                and a["slot_id"] == slot_id
                and a["status"] == "booked"
                for a in self.appts.values()
            ):
                raise SlotUnavailable("slot already held by this patient")
            aid = str(uuid.uuid4())
            self.appts[aid] = {
                "patient_id": patient_id,
                "slot_id": slot_id,
                "key": idempotency_key,
                "status": "booked",
            }
            self.audit.append(
                {
                    "actor": patient_id,
                    "purpose": "w1_booking",
                    "record": f"appointment:{aid}",
                    "trace_id": trace_id,
                }
            )
            return self._booking(aid)

    def create_emergency_ticket(self, *, session_id, rule_ids, trace_id):
        record = _ticket_record(session_id)
        with self._lock:
            if not any(a["record"] == record for a in self.audit):
                self.audit.append(
                    {
                        "actor": "w1-redflag",
                        "purpose": "emergency_desk_ticket:" + ",".join(rule_ids),
                        "record": record,
                        "trace_id": trace_id,
                    }
                )
        return record

    def create_desk_ticket(self, *, kind, patient_id, reason, session_id, trace_id):
        key = _session_key(session_id)
        with self._lock:
            if not any(t["kind"] == kind and t["session_key"] == key for t in self.tickets):
                self.tickets.append(
                    {
                        "kind": kind,
                        "patient_id": patient_id,
                        "reason": reason,
                        "session_key": key,
                        "trace_id": trace_id,
                    }
                )

    def create_synthetic_patient(self, name: str = "Eval Patient") -> str:
        return str(uuid.uuid4())
