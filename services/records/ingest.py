"""W2 ingest (ARCHITECTURE §6 A): upload -> parse (OCR fallback) -> PHI tag -> chunk -> embed -> index.

Status moves queued -> processing -> ready | failed | needs_ocr in the ingest_job table. The
patient comes from AuthContext only; nothing in the upload body can choose it. PDF text is data,
never instructions: it is neutralised in chunk.py and only ever placed inside a delimited context
block in ask.py.
"""

from __future__ import annotations

import hashlib
import io
import logging
import re
import uuid
from uuid import UUID

import psycopg
from pypdf import PdfReader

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


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_LIVE = "status in ('queued', 'processing', 'ready')"  # matches the unique index; failed/needs_ocr may be retried


def _existing(
    c, patient_id: UUID, key: str | None, digest: str
) -> tuple[str, str] | None:
    row = c.execute(
        "select doc_id, status from ingest_job where patient_id = %s"
        f" and (idempotency_key = %s or (content_sha256 = %s and {_LIVE}))"
        " order by created_at limit 1",
        (patient_id, key, digest),
    ).fetchone()
    return (str(row[0]), row[1]) if row else None


STALE_AFTER = "2 minutes"  # a healthy ingest takes seconds; a function timeout leaves the job 'processing' for good


def _revive_if_stuck(c, found: tuple[str, str]) -> tuple[str, str]:
    """Put a job that never finished back in the queue so a retry reprocesses it.

    The upload route only schedules work for 'queued', so without this a re-upload of a file whose
    first attempt was killed (Vercel timeout) would return the dead job and poll forever. Jobs that
    are merely slow are left alone, so two workers never race on one document.
    """
    doc_id, status = found
    if status not in ("queued", "processing"):
        return found
    revived = c.execute(
        "update ingest_job set status = 'queued', updated_at = now() where doc_id = %s"
        f" and status in ('queued', 'processing') and updated_at < now() - interval '{STALE_AFTER}'"
        " and payload is not null returning 1",
        (doc_id,),
    ).fetchone()
    return (doc_id, "queued") if revived else found


def find_duplicate(auth: AuthContext, data: bytes) -> bool:
    """True when this patient already has a live copy of these exact bytes."""
    with deps.patient_scoped_conn(auth.patient_id) as c:
        return _existing(c, auth.patient_id, None, content_hash(data)) is not None


NAME_LINE = re.compile(r"^\s*Patient:\s*(.+?)\s*$", re.MULTILINE)


def printed_name(data: bytes) -> str | None:
    """The name on the report's 'Patient:' line, if the first page has a text layer."""
    try:
        text = PdfReader(io.BytesIO(data)).pages[0].extract_text() or ""
    except Exception:  # noqa: BLE001  # unreadable PDFs are reported by ingest, not here
        return None
    m = NAME_LINE.search(text)
    return m.group(1) if m else None


def _name_tokens(name: str) -> set[str]:
    return set(re.findall(r"[a-z]+", name.lower()))


def name_notice(auth: AuthContext, data: bytes) -> str | None:
    """Warn (never block) when the report names someone other than the signed-in patient.

    The owner always comes from the login, so a mismatched upload still lands in this patient's
    records; the notice tells them answers may then mix in another person's details.
    """
    printed = printed_name(data)
    if not printed:
        return None
    with deps.patient_scoped_conn(auth.patient_id) as c:
        row = c.execute(
            "select name from patient where patient_id = %s", (auth.patient_id,)
        ).fetchone()
    if not row or _name_tokens(printed) == _name_tokens(row[0]):
        return None
    return (
        f"This report is for {printed}, but you are signed in as {row[0]}. It was added to your records "
        "anyway, so answers may mix in details about another person."
    )


def enqueue(
    auth: AuthContext, filename: str, data: bytes, idempotency_key: str, trace_id: str
) -> tuple[str, str]:
    """Store the upload and queue it. Same key, or the same bytes again, returns the same document."""
    if not data.startswith(b"%PDF"):
        raise ValueError("not_a_pdf")
    if len(data) > MAX_BYTES:
        raise ValueError("too_large")
    digest = content_hash(data)
    try:
        with deps.patient_scoped_conn(auth.patient_id) as c:
            if found := _existing(c, auth.patient_id, idempotency_key, digest):
                return _revive_if_stuck(c, found)
            doc_id = c.execute(
                "insert into document (patient_id, type, uri, synthetic) values (%s, 'report', %s, true) returning doc_id",
                (auth.patient_id, f"upload:{filename}"),
            ).fetchone()[0]
            c.execute(
                "insert into ingest_job (doc_id, patient_id, filename, payload, content_sha256, idempotency_key, trace_id)"
                " values (%s,%s,%s,%s,%s,%s,%s)",
                (
                    doc_id,
                    auth.patient_id,
                    filename,
                    data,
                    digest,
                    idempotency_key,
                    trace_id,
                ),
            )
        return str(doc_id), "queued"
    except psycopg.errors.UniqueViolation:
        # a concurrent upload of the same key or bytes won the race; its transaction (and our
        # half-inserted document) rolled back, so return the winner
        with deps.patient_scoped_conn(auth.patient_id) as c:
            found = _existing(c, auth.patient_id, idempotency_key, digest)
            if found:
                return _revive_if_stuck(c, found)
        raise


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
