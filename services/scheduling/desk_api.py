"""HTTP routes for the front desk (/desk). Every route needs a staff token; writes need an Idempotency-Key."""

import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel

from . import desk
from .repo import _conn


class ReassignIn(BaseModel):
    slot_id: str


class BookIn(BaseModel):
    slot_id: str


# module level: FastAPI resolves string annotations against module globals, not a function's locals
Key = Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)]


def build_desk_router(get_staff: Callable[..., Any]) -> APIRouter:
    router = APIRouter()

    def api_error(status: int, code: str, message: str):
        from api.errors import (
            ApiError,
        )  # imported here: this package must import without the API layer

        return ApiError(status, code, message)

    def uid(value: str) -> str:
        try:
            return str(uuid.UUID(value))
        except ValueError:
            raise api_error(404, "not_found", "Not found.") from None

    def run(request: Request, fn, *, key: str | None = None, write: bool = False):
        if write and not key:
            raise api_error(
                400, "idempotency_key_required", "Send an Idempotency-Key header."
            )
        trace_id = getattr(request.state, "trace_id", "")
        try:
            with _conn() as c:
                return fn(c, trace_id)
        except desk.DeskError as e:
            raise api_error(e.status, e.code, e.message) from None

    @router.get("/queue")
    def get_queue(request: Request, staff: Annotated[Any, Depends(get_staff)]):
        return run(request, lambda c, t: desk.queue(c, staff.user_id, t))

    @router.get("/patients/{patient_id}")
    def patient(
        patient_id: str, request: Request, staff: Annotated[Any, Depends(get_staff)]
    ):
        pid = uid(patient_id)
        return run(request, lambda c, t: desk.patient_details(c, pid, staff.user_id, t))

    @router.get("/specialties")
    def get_specialties(request: Request, staff: Annotated[Any, Depends(get_staff)]):
        return run(request, lambda c, t: {"specialties": desk.specialties(c)})

    @router.get("/tickets/{ticket_id}/availability")
    def availability(
        ticket_id: str,
        specialty: Annotated[str, Query(min_length=1, max_length=60)],
        request: Request,
        staff: Annotated[Any, Depends(get_staff)],
    ):
        tid = uid(ticket_id)
        return run(
            request,
            lambda c, t: {
                "doctors": desk.availability(c, tid, specialty, staff.user_id, t)
            },
        )

    @router.post("/tickets/{ticket_id}/book")
    def book(
        ticket_id: str,
        body: BookIn,
        request: Request,
        staff: Annotated[Any, Depends(get_staff)],
        idempotency_key: Key = None,
    ):
        tid, sid = uid(ticket_id), uid(body.slot_id)
        return run(
            request,
            lambda c, t: desk.book_for_ticket(c, tid, sid, staff.user_id, t),
            key=idempotency_key,
            write=True,
        )

    @router.post("/tickets/{ticket_id}/resolve")
    def resolve(
        ticket_id: str,
        request: Request,
        staff: Annotated[Any, Depends(get_staff)],
        idempotency_key: Key = None,
    ):
        tid = uid(ticket_id)

        def go(c, t):
            desk.resolve_ticket(c, tid, staff.user_id, t)
            return {"status": "resolved"}

        return run(request, go, key=idempotency_key, write=True)

    @router.post("/appointments/{appt_id}/cancel")
    def cancel(
        appt_id: str,
        request: Request,
        staff: Annotated[Any, Depends(get_staff)],
        idempotency_key: Key = None,
    ):
        aid = uid(appt_id)
        return run(
            request,
            lambda c, t: {"status": desk.cancel(c, aid, staff.user_id, t)},
            key=idempotency_key,
            write=True,
        )

    @router.get("/appointments/{appt_id}/alternatives")
    def alternatives(
        appt_id: str, request: Request, staff: Annotated[Any, Depends(get_staff)]
    ):
        aid = uid(appt_id)
        return run(
            request, lambda c, t: {"slots": desk.alternatives(c, aid, staff.user_id, t)}
        )

    @router.post("/appointments/{appt_id}/reassign")
    def reassign(
        appt_id: str,
        body: ReassignIn,
        request: Request,
        staff: Annotated[Any, Depends(get_staff)],
        idempotency_key: Key = None,
    ):
        aid, sid = uid(appt_id), uid(body.slot_id)

        def go(c, t):
            desk.reassign(c, aid, sid, staff.user_id, t)
            return {"status": "moved"}

        return run(request, go, key=idempotency_key, write=True)

    return router
