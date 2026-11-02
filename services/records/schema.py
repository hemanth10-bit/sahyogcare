"""Tables W2 needs that the core migration lacks (job queue). Now also migration 0002_ingest_job.sql; this stays as an idempotent safety net.

ingest_job has no RLS on purpose: the worker claims jobs across patients. Every API read of it
filters on patient_id from the auth context.
"""

from . import deps

DDL = """
create table if not exists ingest_job (
    job_id          uuid primary key default gen_random_uuid(),
    doc_id          uuid not null references document on delete cascade,
    patient_id      uuid not null references patient,
    status          text not null default 'queued'
                    check (status in ('queued', 'processing', 'ready', 'failed', 'needs_ocr')),
    detail          text,
    filename        text,
    payload         bytea,
    content_sha256  text,
    idempotency_key text not null,
    trace_id        text not null,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    unique (patient_id, idempotency_key)
);
alter table ingest_job add column if not exists content_sha256 text;
create unique index if not exists ingest_job_patient_content
    on ingest_job (patient_id, content_sha256)
    where content_sha256 is not null and status in ('queued', 'processing', 'ready');
grant select, insert, update, delete on ingest_job to sahyog_app;
"""


def ensure_schema() -> None:
    with deps.conn() as c:
        c.execute(DDL)
