"""W2 ingest (ARCHITECTURE §6 A): upload -> parse (OCR fallback) -> PHI tag -> chunk -> embed -> index.

Status moves queued -> processing -> ready | failed | needs_ocr in the ingest_job table. The
patient comes from AuthContext only; nothing in the upload body can choose it. PDF text is data,
never instructions: it is neutralised in chunk.py and only ever placed inside a delimited context
block in ask.py.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from uuid import UUID

from . import deps, parse, phi
from .chunk import chunk_pages
from .models import AuthContext

log = logging.getLogger("sahyog.records.ingest")

BATCH = 64
MAX_BYTES = 10 * 1024 * 1024
_embed_cache: dict[
    str, list[float]
] = {}  # content hash -> vector; process-local so nothing crosses patients on disk


def vec_literal(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"


def embed_cached(texts: list[str]) -> list[list[float]]:
    keys = [hashlib.sha256(t.encode()).hexdigest() for t in texts]
    missing = list(dict.fromkeys(k for k in keys if k not in _embed_cache))
    by_key = dict(zip(keys, texts, strict=True))
    for i in range(0, len(missing), BATCH):
        batch = missing[i : i + BATCH]
        for k, v in zip(
            batch, deps.embedder().embed([by_key[k] for k in batch]), strict=True
        ):
            _embed_cache[k] = v
    return [_embed_cache[k] for k in keys]


def enqueue(
    auth: AuthContext, filename: str, data: bytes, idempotency_key: str, trace_id: str
) -> tuple[str, str]:
    """Store the upload and queue it. Same key from the same patient returns the same document."""
    if not data.startswith(b"%PDF"):
        raise ValueError("not_a_pdf")
    if len(data) > MAX_BYTES:
        raise ValueError("too_large")
    with deps.patient_scoped_conn(auth.patient_id) as c:
        row = c.execute(
            "select doc_id, status from ingest_job where patient_id = %s and idempotency_key = %s",
            (auth.patient_id, idempotency_key),
        ).fetchone()
        if row:
            return str(row[0]), row[1]
        doc_id = c.execute(
            "insert into document (patient_id, type, uri, synthetic) values (%s, 'report', %s, true) returning doc_id",
            (auth.patient_id, f"upload:{filename}"),
        ).fetchone()[0]
        c.execute(
            "insert into ingest_job (doc_id, patient_id, filename, payload, idempotency_key, trace_id)"
            " values (%s,%s,%s,%s,%s,%s)",
            (doc_id, auth.patient_id, filename, data, idempotency_key, trace_id),
        )
    return str(doc_id), "queued"


def _set(
    c, doc_id: UUID, patient_id: UUID, status: str, detail: str | None = None
) -> None:
    c.execute(
        "update ingest_job set status = %s, detail = %s, updated_at = now(),"
        " payload = case when %s in ('ready','failed','needs_ocr') then null else payload end"
        " where doc_id = %s and patient_id = %s",
        (status, detail, status, doc_id, patient_id),
    )


def process(doc_id: UUID | str, patient_id: UUID | str) -> str:
    """Run one queued job to a terminal status and return it. Safe to call twice (second is a no-op)."""
    doc_id, patient_id = UUID(str(doc_id)), UUID(str(patient_id))
    with deps.patient_scoped_conn(patient_id) as c:
        row = c.execute(
            "update ingest_job set status = 'processing', updated_at = now()"
            " where doc_id = %s and patient_id = %s and status = 'queued' returning payload, trace_id",
            (doc_id, patient_id),
        ).fetchone()
    if row is None:
        return "noop"
    payload, trace_id = bytes(row[0]), row[1]
    try:
        parsed = parse.parse_pdf(payload)
        if parsed.needs_ocr:
            why = "needs OCR: scanned pages and " + (
                "OCR found no text"
                if parse.ocr_available()
                else "the OCR binary (tesseract) is not available here"
            )
            with deps.patient_scoped_conn(patient_id) as c:
                _set(c, doc_id, patient_id, "needs_ocr", why)
            return "needs_ocr"
        chunks = chunk_pages(parsed.pages)
        vectors = embed_cached([ch.text for ch in chunks])
        tags = phi.tag("\n".join(parsed.pages))
        with deps.patient_scoped_conn(patient_id) as c:
            for ch, v in zip(chunks, vectors, strict=True):
                c.execute(
                    "insert into doc_chunk (doc_id, patient_id, page, text, embedding) values (%s,%s,%s,%s,%s::vector)",
                    (doc_id, patient_id, ch.page, ch.text, vec_literal(v)),
                )
            c.execute(
                "update document set phi_status = 'tagged' where doc_id = %s and patient_id = %s",
                (doc_id, patient_id),
            )
            detail = f"{len(chunks)} chunks; phi: {','.join(tags) or 'none'}"
            if parsed.empty_pages:
                detail += f"; pages without text: {parsed.empty_pages}"
            _set(c, doc_id, patient_id, "ready", detail)
        return "ready"
    except Exception as e:  # noqa: BLE001  # status must not stay 'processing'; log type and trace only (no identified data)
        log.error("ingest failed trace=%s err=%s", trace_id, type(e).__name__)
        with deps.patient_scoped_conn(patient_id) as c:
            _set(c, doc_id, patient_id, "failed", f"ingest error: {type(e).__name__}")
        return "failed"


def run_pending(limit: int = 20) -> int:
    """In-process worker pass: claim queued jobs (any patient) and process each under its own patient scope."""
    with deps.conn() as c:
        rows = c.execute(
            "select doc_id, patient_id from ingest_job where status = 'queued' order by created_at limit %s",
            (limit,),
        ).fetchall()
    for doc_id, pid in rows:
        process(doc_id, pid)
    return len(rows)


def status(
    auth: AuthContext, doc_id: str, trace_id: str
) -> tuple[str, str | None] | None:
    """None when the document is not the caller's (or does not exist): the two are indistinguishable by design."""
    from . import audit

    try:
        did = UUID(doc_id)
    except ValueError:
        return None
    with deps.patient_scoped_conn(auth.patient_id) as c:
        row = c.execute(
            "select status, detail from ingest_job where doc_id = %s and patient_id = %s",
            (did, auth.patient_id),
        ).fetchone()
        audit.record_read(
            c,
            auth,
            record=f"document:{did}",
            purpose="status" if row else "denied:foreign_document",
            trace_id=trace_id,
        )
    return (row[0], row[1]) if row else None


def new_trace_id() -> str:
    return uuid.uuid4().hex
