"""W1 HTTP layer. Lane 1 mounts `build_router(get_patient_id)` at /w1 and supplies the auth dependency.

Contract:
  POST /triage {session_id, text, age?, language?} -> {status: red_flag|clarify|shortlist, message, specialty?, options?, handoff?}
  POST /choose {session_id, slot_id, idempotency_key} -> {status: booked, booking_id, doctor, start}
                                                          | {status: slot_unavailable, message, options}
  POST /handoff {session_id} (+ Idempotency-Key header) -> {status: queued}: the patient asks for the front desk;
                                                          it puts a card in the desk queue (one per session)
  errors: {error: {code, message, trace_id}}
The graph thread id is "<patient_id>:<session_id>", so one patient can never resume another patient's session.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from langgraph.types import Command
from pydantic import BaseModel, Field

from .graph import build_graph
from .repo import PgRepo, Repo
from .specialty import LLM, NullLLM

log = logging.getLogger("sahyog.w1")


class TriageIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=2000)
    age: int | None = Field(default=None, ge=0, le=120)
    language: str | None = None


class HandoffIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)


# module level: FastAPI resolves string annotations against module globals, not a function's locals
Key = Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)]


class ChooseIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    slot_id: str
    idempotency_key: str = Field(min_length=8, max_length=128)


def _err(status: int, code: str, message: str, trace_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "trace_id": trace_id}},
    )


def _default_llm() -> LLM:
    try:
        from services.agent.llm import get_llm_client  # type: ignore[import-not-found]

        return get_llm_client()
    except Exception:  # noqa: BLE001
        log.warning("no LLM adapter available; fuzzy matching disabled")
        return NullLLM()


async def _default_checkpointer() -> Any:
    """Prefer Lane 1's factory (name assumed: get_checkpointer); else own Postgres saver; else memory (single process only)."""
    try:
        from services.agent import checkpointer as shared  # type: ignore[import-not-found]

        for name in ("get_checkpointer", "make_checkpointer", "checkpointer"):
            fn = getattr(shared, name, None)
            if callable(fn):
                cp = fn()
                if hasattr(cp, "__await__"):
                    cp = await cp
                # Lane 1's `checkpointer` is a sync @contextmanager, not a saver; handing that to
                # LangGraph raises TypeError (seen on Vercel). Only accept a real saver here.
                from langgraph.checkpoint.base import BaseCheckpointSaver

                if isinstance(cp, BaseCheckpointSaver):
                    return cp
    except Exception:
        log.warning("shared checkpointer unavailable", exc_info=True)
    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool

        url = os.environ.get(
            "DATABASE_URL", "postgresql://sahyog:sahyog@localhost:5432/sahyog"
        )
        pool = AsyncConnectionPool(
            url,
            kwargs={
                "autocommit": True,
                "prepare_threshold": 0,
                "row_factory": dict_row,
            },
            min_size=1,
            max_size=2,  # one small pool per serverless instance; the pooler caps total connections
            open=False,
        )
        await pool.open()
        saver = AsyncPostgresSaver(pool)
        await saver.setup()
        return saver
    except Exception:
        log.warning(
            "postgres checkpointer unavailable; using in-memory (state lost on restart)",
            exc_info=True,
        )
        from langgraph.checkpoint.memory import MemorySaver

        return MemorySaver()


def build_router(
    get_patient_id: Callable[..., str],
    *,
    repo: Repo | None = None,
    llm: LLM | None = None,
    checkpointer: Any = None,
) -> APIRouter:
    router = APIRouter()
    repo = repo or PgRepo()
    holder: dict[str, Any] = {}

    async def graph():
        # compiled once, on first request (needs an event loop for the async saver)
        if "g" not in holder:
            cp = (
                checkpointer
                if checkpointer is not None
                else await _default_checkpointer()
            )
            holder["g"] = build_graph(repo, llm or _default_llm(), cp)
        return holder["g"]

    async def queue_for_desk(
        patient_id: str, session_id: str, reason: str, trace_id: str
    ) -> bool:
        """Put a card in the front desk queue (one per session). Same session id the graph uses, so a
        hand-off the graph already queued is not queued twice. Never raises: returns whether it worked."""
        try:
            await run_in_threadpool(
                repo.create_desk_ticket,
                kind="front_desk",
                patient_id=str(patient_id),
                reason=reason,
                session_id=f"{patient_id}:{session_id}",
                trace_id=trace_id,
            )
            return True
        except Exception:  # noqa: BLE001  # type and trace only: no identified data in logs
            log.error("desk hand-off failed reason=%s trace=%s", reason, trace_id)
            return False

    def cfg(patient_id: str, session_id: str) -> dict:
        return {
            "configurable": {
                "thread_id": f"{patient_id}:{session_id}",
                "patient_id": patient_id,
            }
        }

    @router.post("/triage")
    async def triage(body: TriageIn, patient_id: str = Depends(get_patient_id)):
        trace_id = uuid.uuid4().hex
        try:
            g = await graph()
            inp: dict[str, Any] = {
                "turns": [body.text],
                "session_id": f"{patient_id}:{body.session_id}",
                "trace_id": trace_id,
            }
            if body.age is not None:
                inp["age"] = body.age
            if body.language:
                inp["language"] = body.language
            out = await g.ainvoke(inp, cfg(patient_id, body.session_id))
        except Exception:
            log.exception(
                "triage failed trace_id=%s", trace_id
            )  # no request text in the log
            return _err(
                500,
                "internal_error",
                "Something went wrong. Please try again or contact the front desk.",
                trace_id,
            )
        status = out["status"]
        resp: dict[str, Any] = {
            "status": "shortlist"
            if status == "shortlist"
            else "red_flag"
            if status == "red_flag"
            else "clarify",
            "message": out["message"],
            "trace_id": trace_id,
        }
        if status == "shortlist":
            resp.update(specialty=out["specialty"], options=out["options"])
        elif status in ("front_desk", "no_doctors"):
            resp["handoff"] = "front_desk"
            if (
                status == "no_doctors"
            ):  # the graph queues the low-confidence hand-off itself; this one it does not
                await queue_for_desk(
                    patient_id, body.session_id, "no_doctors", trace_id
                )
        return resp

    @router.post("/handoff")
    async def handoff(
        body: HandoffIn,
        idempotency_key: Key = None,
        patient_id: str = Depends(get_patient_id),
    ):
        """The patient chose "talk to the front desk". Say so only if a card really was queued."""
        trace_id = uuid.uuid4().hex
        if not idempotency_key:
            return _err(
                400,
                "idempotency_key_required",
                "Send an Idempotency-Key header.",
                trace_id,
            )
        if not await queue_for_desk(
            patient_id, body.session_id, "patient_requested", trace_id
        ):
            return _err(
                500,
                "internal_error",
                "We could not reach the front desk just now. Please try again, or call the hospital.",
                trace_id,
            )
        return {"status": "queued", "trace_id": trace_id}

    @router.post("/choose")
    async def choose(body: ChooseIn, patient_id: str = Depends(get_patient_id)):
        trace_id = uuid.uuid4().hex
        try:
            # a replay after the run has finished: answer from the stored booking, never re-run the graph
            prior = await run_in_threadpool(
                repo.get_booking_by_key,
                patient_id=patient_id,
                idempotency_key=body.idempotency_key,
            )
            if prior is not None:
                if prior.slot_id != body.slot_id:
                    return _err(
                        409,
                        "idempotency_conflict",
                        "That request key was already used for a different slot.",
                        trace_id,
                    )
                return {
                    "status": "booked",
                    "booking_id": prior.booking_id,
                    "doctor": prior.doctor,
                    "start": prior.start,
                }
            g = await graph()
            c = cfg(patient_id, body.session_id)
            snap = await g.aget_state(c)
            if "ask_patient" not in (snap.next or ()):
                return _err(
                    409,
                    "no_pending_choice",
                    "There is nothing to choose for this session. Start with a new description.",
                    trace_id,
                )
            out = await g.ainvoke(
                Command(
                    resume={
                        "slot_id": body.slot_id,
                        "idempotency_key": body.idempotency_key,
                    }
                ),
                c,
            )
        except Exception as e:
            log.exception("choose failed trace_id=%s", trace_id)
            if type(e).__name__ == "IdempotencyConflict":
                return _err(
                    409,
                    "idempotency_conflict",
                    "That request key was already used for a different booking.",
                    trace_id,
                )
            return _err(
                500,
                "internal_error",
                "Something went wrong. Please try again or contact the front desk.",
                trace_id,
            )
        status = out["status"]
        if status == "booked":
            b = out["booking"]
            return {
                "status": "booked",
                "booking_id": b["booking_id"],
                "doctor": b["doctor"],
                "start": b["start"],
                "trace_id": trace_id,
            }
        if status == "slot_unavailable":
            return {
                "status": "slot_unavailable",
                "message": out["message"],
                "options": out["options"],
                "trace_id": trace_id,
            }
        if status == "invalid_choice":
            return _err(422, "invalid_choice", out["message"], trace_id)
        if status == "conflict":
            return _err(409, "idempotency_conflict", out["message"], trace_id)
        await queue_for_desk(patient_id, body.session_id, status or "handoff", trace_id)
        return {
            "status": "clarify",
            "message": out.get("message", ""),
            "handoff": "front_desk",
            "trace_id": trace_id,
        }

    return router
