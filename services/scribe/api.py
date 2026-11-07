"""HTTP routes for the scribe: /scribe (doctor), /pharmacy (pharmacist), /visits (patient).

Every write needs an Idempotency-Key. Roles are separate: each router takes its own auth dependency, so a
doctor token cannot open the pharmacy or the front desk, and the reverse. No route logs or echoes transcript text.
"""

import logging
import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from services.agent import tracing
from services.agent.db import conn

from . import service
from .service import ScribeError

log = logging.getLogger("sahyog.scribe")

Key = Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)]


class StartIn(BaseModel):
    appt_id: str


class TranscriptIn(BaseModel):
    text: str = Field(min_length=3, max_length=20000)


class MedIn(BaseModel):
    said: str | None = Field(default=None, max_length=120)
    molecule: str | None = Field(default=None, max_length=120)
    dose: str | None = Field(default=None, max_length=60)
    frequency: str | None = Field(default=None, max_length=80)
    duration: str | None = Field(default=None, max_length=60)


class EditIn(BaseModel):
    S: list[str] | None = Field(default=None, max_length=40)
    O: list[str] | None = Field(default=None, max_length=40)
    A: list[str] | None = Field(default=None, max_length=40)
    P: list[str] | None = Field(default=None, max_length=40)
    medicines: list[MedIn] | None = Field(default=None, max_length=30)
    tests_ordered: list[str] | None = Field(default=None, max_length=20)


class RejectIn(BaseModel):
    comment: str = Field(min_length=1, max_length=500)


class FulfilIn(BaseModel):
    detail: str | None = Field(default=None, max_length=200)


def _err(e: ScribeError):
    from api.errors import (
        ApiError,
    )  # here so this package imports without the API layer

    return ApiError(e.status, e.code, e.message)


def _uid(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        from api.errors import ApiError

        raise ApiError(404, "not_found", "Not found.") from None


def _need_key(key: str | None) -> None:
    if not key:
        from api.errors import ApiError

        raise ApiError(
            400, "idempotency_key_required", "Send an Idempotency-Key header."
        )


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


def build_doctor_router(get_doctor: Callable[..., Any]) -> APIRouter:
    router = APIRouter()

    def guard(fn):
        try:
            return fn()
        except ScribeError as e:
            raise _err(e) from None

    @router.get("/day")
    def get_day(request: Request, doc: Annotated[Any, Depends(get_doctor)]):
        def go():
            with conn() as c:
                return {
                    "appointments": service.day(
                        c, doc.doctor_id, doc.user_id, _trace(request)
                    )
                }

        return guard(go)

    @router.get("/drafts")
    def get_drafts(doc: Annotated[Any, Depends(get_doctor)]):
        def go():
            with conn() as c:
                return {"drafts": service.parked(c, doc.doctor_id)}

        return guard(go)

    @router.post("/encounters")
    def start(
        body: StartIn,
        request: Request,
        doc: Annotated[Any, Depends(get_doctor)],
        idempotency_key: Key = None,
    ):
        _need_key(idempotency_key)

        def go():
            with conn() as c:
                return service.start_encounter(
                    c, doc.doctor_id, _uid(body.appt_id), doc.user_id, _trace(request)
                )

        return guard(go)

    @router.get("/encounters/{encounter_id}")
    def get_encounter(encounter_id: str, doc: Annotated[Any, Depends(get_doctor)]):
        def go():
            with conn() as c:
                return service.view(c, doc.doctor_id, _uid(encounter_id))

        return guard(go)

    @router.post("/encounters/{encounter_id}/transcript")
    def transcript(
        encounter_id: str,
        body: TranscriptIn,
        request: Request,
        doc: Annotated[Any, Depends(get_doctor)],
        idempotency_key: Key = None,
    ):
        _need_key(idempotency_key)
        return guard(
            lambda: service.submit_transcript(
                conn,
                doc.doctor_id,
                _uid(encounter_id),
                body.text,
                doc.user_id,
                _trace(request),
            )
        )

    @router.post("/encounters/{encounter_id}/amend")
    def amend(
        encounter_id: str,
        request: Request,
        doc: Annotated[Any, Depends(get_doctor)],
        idempotency_key: Key = None,
    ):
        _need_key(idempotency_key)

        def go():
            with conn() as c:
                return service.amend(
                    c, doc.doctor_id, _uid(encounter_id), doc.user_id, _trace(request)
                )

        return guard(go)

    @router.post("/notes/{note_id}/edit")
    def edit(
        note_id: str,
        body: EditIn,
        request: Request,
        doc: Annotated[Any, Depends(get_doctor)],
        idempotency_key: Key = None,
    ):
        _need_key(idempotency_key)
        data = body.model_dump(exclude_none=True)
        if "medicines" in data:
            data["medicines"] = [m.model_dump() for m in body.medicines or []]

        def go():
            with conn() as c:
                return service.edit(
                    c, doc.doctor_id, _uid(note_id), data, doc.user_id, _trace(request)
                )

        return guard(go)

    @router.post("/notes/{note_id}/reject")
    def reject(
        note_id: str,
        body: RejectIn,
        request: Request,
        doc: Annotated[Any, Depends(get_doctor)],
        idempotency_key: Key = None,
    ):
        _need_key(idempotency_key)
        return guard(
            lambda: service.reject(
                conn,
                doc.doctor_id,
                _uid(note_id),
                body.comment,
                doc.user_id,
                _trace(request),
            )
        )

    @router.post("/notes/{note_id}/send-to-pharmacy")
    def send_to_pharmacy(
        note_id: str,
        request: Request,
        doc: Annotated[Any, Depends(get_doctor)],
        idempotency_key: Key = None,
    ):
        _need_key(idempotency_key)

        def go():
            with conn() as c:
                return service.send_to_pharmacy(
                    c, doc.doctor_id, _uid(note_id), doc.user_id, _trace(request)
                )

        return guard(go)

    @router.post("/transcribe")
    async def transcribe(request: Request, doc: Annotated[Any, Depends(get_doctor)]):
        """One chunk of dictation (raw audio body) in, text out. The audio is not stored; the text is not
        logged. The doctor reads and corrects it before it becomes the transcript."""
        from api.errors import ApiError
        from services.agent.stt import MAX_AUDIO_BYTES, get_transcriber

        audio = await request.body()
        if not audio:
            raise ApiError(422, "invalid_request", "No audio received.")
        if len(audio) > MAX_AUDIO_BYTES:
            raise ApiError(
                413, "too_large", "That recording is too long. Send shorter pieces."
            )
        try:
            with tracing.observation("stt.transcribe", audio_bytes=len(audio)) as obs:
                try:
                    text = await run_in_threadpool(get_transcriber().transcribe, audio)
                except Exception as e:
                    obs.set(outcome=type(e).__name__)
                    raise
                obs.set(outcome="ok", text_chars=len(text))
        except Exception:  # noqa: BLE001 - provider detail stays out of the response and the log
            log.error("speech to text failed trace=%s", _trace(request))
            raise ApiError(
                502,
                "stt_unavailable",
                "Speech to text is not available. Type or paste the transcript.",
            ) from None
        return {"text": text}

    @router.post("/notes/{note_id}/sign")
    def sign(
        note_id: str,
        request: Request,
        doc: Annotated[Any, Depends(get_doctor)],
        idempotency_key: Key = None,
    ):
        _need_key(idempotency_key)

        def go():
            with conn() as c:
                return service.sign(
                    c, doc.doctor_id, _uid(note_id), doc.user_id, _trace(request)
                )

        out, sms = guard(go)
        service.send_sms(
            sms, _trace(request)
        )  # after the commit: a message failure cannot undo a signed note
        return out

    return router


def build_pharmacy_router(get_pharmacist: Callable[..., Any]) -> APIRouter:
    router = APIRouter()

    @router.get("/queue")
    def queue(request: Request, who: Annotated[Any, Depends(get_pharmacist)]):
        with conn() as c:
            return service.pharmacy_queue(c, who.user_id, _trace(request))

    def act(action: str):
        def handler(
            rx_id: str,
            request: Request,
            who: Annotated[Any, Depends(get_pharmacist)],
            body: FulfilIn | None = None,
            idempotency_key: Key = None,
        ):
            _need_key(idempotency_key)
            try:
                with conn() as c:
                    return service.fulfil(
                        c,
                        _uid(rx_id),
                        action,
                        body.detail if body else None,
                        who.user_id,
                        _trace(request),
                    )
            except ScribeError as e:
                raise _err(e) from None

        return handler

    router.post("/lines/{rx_id}/confirm")(act("confirmed"))
    router.post("/lines/{rx_id}/decline")(act("declined"))
    router.post("/lines/{rx_id}/dispense")(act("dispensed"))
    router.post("/lines/{rx_id}/substitute")(act("substituted"))
    router.post("/lines/{rx_id}/unavailable")(act("unavailable"))
    return router


def build_visits_router(get_patient_id: Callable[..., Any]) -> APIRouter:
    router = APIRouter()

    @router.get("/visits")
    def visits(patient_id: Annotated[str, Depends(get_patient_id)]):
        with conn() as c:
            return {"visits": service.my_visits(c, patient_id)}

    return router
