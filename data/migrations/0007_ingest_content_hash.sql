-- Identical re-uploads by the same patient reuse the existing document instead of adding a copy
-- (three copies of one PDF crowded the top search results). The hash is of the uploaded bytes.
-- Failed and needs_ocr jobs are left out of the unique index so the same file can be retried.
alter table ingest_job add column if not exists content_sha256 text;
create unique index if not exists ingest_job_patient_content
    on ingest_job (patient_id, content_sha256)
    where content_sha256 is not null and status in ('queued', 'processing', 'ready');
