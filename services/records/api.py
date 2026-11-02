"""W2 HTTP surface. Lane 1 mounts the router at /w2 and supplies get_patient_id (auth dependency).

The patient id comes only from that dependency, never from the body, query or form.
"""

# no `from __future__ import annotations`: FastAPI must resolve the local `auth` dependency in Annotated
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, UploadFile
from fastapi.responses import JSONResponse

from . import ingest
from .ask import ask
from .models import AskRequest, AskResponse, AuthContext, StatusResponse, UploadResponse


def _err(status: int, code: str, message: str, trace_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "trace_id": trace_id}},
    )


def build_router(get_patient_id: Callable[..., str]) -> APIRouter:
    router = APIRouter()

    def auth(pid: Annotated[str, Depends(get_patient_id)]) -> AuthContext:
        return AuthContext.for_patient(pid)

    @router.post("/documents", response_model=UploadResponse, status_code=202)
    async def upload(
        bg: BackgroundTasks,
        file: Annotated[UploadFile, File()],
        a: Annotated[AuthContext, Depends(auth)],
        idempotency_key: Annotated[
            str | None, Header(alias="Idempotency-Key", max_length=128)
        ] = None,
    ):
        trace = ingest.new_trace_id()
        if not idempotency_key:
            return _err(
                400,
                "idempotency_key_required",
                "Send an Idempotency-Key header.",
                trace,
            )
        data = await file.read()
        notices = []
        if (n := ingest.name_notice(a, data)) is not None:
            notices.append(n)
        if ingest.find_duplicate(a, data):
            notices.append("You already added this file, so I kept the existing copy.")
        try:
            doc_id, status = ingest.enqueue(
                a, file.filename or "upload.pdf", data, idempotency_key, trace
            )
        except ValueError as e:
            return _err(422, str(e), "Upload a PDF under 10 MB.", trace)
        if status == "queued":
            bg.add_task(
                ingest.process, doc_id, a.patient_id
            )  # in-process worker; run_pending() is the loop equivalent
        return UploadResponse(
            document_id=doc_id, status=status, notice=" ".join(notices) or None
        )

    @router.get("/documents/{document_id}", response_model=StatusResponse)
    def document_status(document_id: str, a: Annotated[AuthContext, Depends(auth)]):
        trace = ingest.new_trace_id()
        found = ingest.status(a, document_id, trace)
        if found is None:
            return _err(404, "not_found", "Document not found.", trace)
        return StatusResponse(status=found[0], detail=found[1])

    @router.post("/ask", response_model=AskResponse)
    def ask_route(body: AskRequest, a: Annotated[AuthContext, Depends(auth)]):
        return ask(a, body.question)

    return router
