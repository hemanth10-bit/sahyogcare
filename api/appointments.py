"""A patient's own appointments (read-only). Scope is the verified token's patient id, applied in SQL (S3).

Shows only what the patient needs: when, which doctor, where, and whether it still stands. No appointment id,
idempotency key or other patient's data is returned. Cancelling or moving stays with the front desk (ADR-17).
"""

from collections.abc import Callable
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends

from services.agent.db import database_url

PAST_LIMIT = 20

_SELECT = """
    select a.status, sl.starts_at, d.name, sp.name, cl.name
      from appointment a
      join slot sl on sl.slot_id = a.slot_id
      join doctor d on d.doctor_id = sl.doctor_id
      join specialty sp on sp.specialty_id = d.specialty_id
      join clinic cl on cl.clinic_id = sl.clinic_id
     where a.patient_id = %s and {where}
     order by sl.starts_at {order}
     limit %s
"""


def _row(r: tuple) -> dict[str, Any]:
    return {
        "status": r[0],
        "start": r[1].isoformat(),
        "doctor": r[2],
        "specialty": r[3],
        "clinic": r[4],
    }


def list_for(patient_id: str) -> dict[str, list[dict[str, Any]]]:
    """upcoming: still booked and not yet started, soonest first.
    past: everything else (visits done, missed, cancelled, or booked but already passed), newest first."""
    with psycopg.connect(database_url(), connect_timeout=5) as c:
        up = c.execute(
            _SELECT.format(
                where="a.status = 'booked' and sl.starts_at >= now()", order="asc"
            ),
            (patient_id, 50),
        ).fetchall()
        past = c.execute(
            _SELECT.format(
                where="not (a.status = 'booked' and sl.starts_at >= now())",
                order="desc",
            ),
            (patient_id, PAST_LIMIT),
        ).fetchall()
    return {"upcoming": [_row(r) for r in up], "past": [_row(r) for r in past]}


def build_appointments_router(get_patient_id: Callable[..., Any]) -> APIRouter:
    router = APIRouter()

    @router.get("/appointments")
    def my_appointments(patient_id: Annotated[str, Depends(get_patient_id)]):
        return list_for(patient_id)

    return router
