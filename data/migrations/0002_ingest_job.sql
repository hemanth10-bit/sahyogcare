-- W2 ingest queue (was created from services/records/schema.py). No RLS on purpose: the worker
-- claims jobs across patients; every API read filters on patient_id from the auth context.
create table if not exists ingest_job (
    job_id          uuid primary key default gen_random_uuid(),
    doc_id          uuid not null references document on delete cascade,
    patient_id      uuid not null references patient,
    status          text not null default 'queued'
                    check (status in ('queued', 'processing', 'ready', 'failed', 'needs_ocr')),
    detail          text,
    filename        text,
    payload         bytea,
    idempotency_key text not null,
    trace_id        text not null,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    unique (patient_id, idempotency_key)
);
grant select, insert, update, delete on ingest_job to sahyog_app;
