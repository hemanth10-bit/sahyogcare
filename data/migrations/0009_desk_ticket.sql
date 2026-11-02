-- Front desk queue (PRD E2-3): one row per escalation the assistant hands to a person.
-- `reason` holds codes only (red-flag rule ids, 'low_confidence'), never anything a patient typed, so
-- the desk sees who to call and why, not what they described. One ticket per session and kind: a
-- patient who keeps typing in a flagged session does not flood the queue.
create table desk_ticket (
    ticket_id   uuid primary key default gen_random_uuid(),
    kind        text not null check (kind in ('emergency', 'front_desk')),
    patient_id  uuid not null references patient,
    reason      text not null,
    session_key text not null,
    trace_id    text not null,
    status      text not null default 'open' check (status in ('open', 'resolved')),
    created_at  timestamptz not null default now(),
    resolved_at timestamptz,
    resolved_by text,
    unique (kind, session_key)
);
create index on desk_ticket (status, created_at);

alter table desk_ticket enable row level security;
create policy app_all on desk_ticket for all to sahyog_app using (true) with check (true);
grant select, insert, update, delete on desk_ticket to sahyog_app;
