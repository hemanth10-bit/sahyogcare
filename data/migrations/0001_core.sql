-- Core entity model (ARCHITECTURE §7). 14 tables. Language-agnostic keys; no English-only enums.
create extension if not exists vector;

create table specialty (
    specialty_id   serial primary key,
    name           text not null unique,
    red_flag_rules jsonb not null default '[]'
);

create table clinic (
    clinic_id uuid primary key default gen_random_uuid(),
    name      text not null,
    city      text not null,
    kind      text not null check (kind in ('hospital', 'clinic'))
);

create table patient (
    patient_id uuid primary key default gen_random_uuid(),
    abha_id    text unique,
    name       text not null,
    dob        date,
    phone      text,
    language   text not null default 'en',
    synthetic  boolean not null default true
);

create table doctor (
    doctor_id    uuid primary key default gen_random_uuid(),
    specialty_id int  not null references specialty,
    clinic_id    uuid not null references clinic,
    name         text not null,
    languages    text[] not null default '{en}',
    synthetic    boolean not null default true
);
create index on doctor (specialty_id);

-- capacity-based: one slot may hold more than one appointment (assumption 5)
create table slot (
    slot_id   uuid primary key default gen_random_uuid(),
    doctor_id uuid not null references doctor,
    clinic_id uuid not null references clinic,
    starts_at timestamptz not null,
    capacity  int not null default 1 check (capacity > 0),
    unique (doctor_id, starts_at)
);
create index on slot (clinic_id, starts_at);

create table appointment (
    appt_id         uuid primary key default gen_random_uuid(),
    patient_id      uuid not null references patient,
    slot_id         uuid not null references slot,
    status          text not null default 'booked' check (status in ('booked', 'cancelled', 'attended', 'no_show')),
    idempotency_key text not null unique,
    created_at      timestamptz not null default now()
);
-- same patient cannot hold two live bookings on one slot; capacity itself is checked in the booking transaction
create unique index appointment_patient_slot on appointment (patient_id, slot_id) where status = 'booked';

create table consent (
    consent_id uuid primary key default gen_random_uuid(),
    patient_id uuid not null references patient,
    grantee_id uuid not null,
    scope      text not null check (scope in ('LABS', 'ENCOUNTERS')),
    purpose    text not null,
    expires_at timestamptz not null
);
create index on consent (patient_id, grantee_id);

create table document (
    doc_id      uuid primary key default gen_random_uuid(),
    patient_id  uuid not null references patient,
    type        text not null,
    uri         text not null,
    uploaded_at timestamptz not null default now(),
    phi_status  text not null default 'untagged' check (phi_status in ('untagged', 'tagged')),
    synthetic   boolean not null default true
);
create index on document (patient_id);

-- patient_id is denormalised from document so the isolation filter and RLS need no join (S3, ADR-07)
create table doc_chunk (
    chunk_id   uuid primary key default gen_random_uuid(),
    doc_id     uuid not null references document on delete cascade,
    patient_id uuid not null references patient,
    page       int,
    text       text not null,
    embedding  vector(1024) not null
);
create index on doc_chunk (patient_id);
create index on doc_chunk using hnsw (embedding vector_cosine_ops);

create table encounter (
    encounter_id   uuid primary key default gen_random_uuid(),
    appt_id        uuid not null references appointment,
    started_at     timestamptz not null,
    transcript_uri text
);

create table clinical_note (
    note_id      uuid primary key default gen_random_uuid(),
    encounter_id uuid not null references encounter,
    doctor_id    uuid not null references doctor,
    soap_json    jsonb not null,
    status       text not null default 'draft' check (status in ('draft', 'signed')),
    signed_at    timestamptz,
    version      int not null default 1,
    hash         text,
    unique (encounter_id, version),
    check ((status = 'signed') = (signed_at is not null and hash is not null))
);

create table medicine_stock (
    medicine_id text not null,
    clinic_id   uuid not null references clinic,
    composition text not null,
    price       numeric(10, 2),
    qty         int not null check (qty >= 0),
    as_of       timestamptz not null,
    primary key (medicine_id, clinic_id)
);

create table prescription (
    rx_id         uuid primary key default gen_random_uuid(),
    note_id       uuid not null references clinical_note,
    medicine_id   text not null,
    dose          text,
    substitute_ok boolean not null default false
);

create table audit_event (
    audit_id  bigserial primary key,
    actor     text not null,
    role      text not null,
    purpose   text not null,
    record    text not null,
    at        timestamptz not null default now(),
    trace_id  text not null
);

-- S6: signed notes are immutable; an edit is a new version row
create function forbid_signed_note_change() returns trigger language plpgsql as $$
begin
    if old.status = 'signed' then
        raise exception 'signed note % is immutable; create a new version', old.note_id;
    end if;
    if tg_op = 'DELETE' then return old; end if;
    return new;
end $$;
create trigger clinical_note_immutable before update or delete on clinical_note
    for each row execute function forbid_signed_note_change();

-- audit is append-only
create function forbid_audit_change() returns trigger language plpgsql as $$
begin
    raise exception 'audit_event is append-only';
end $$;
create trigger audit_append_only before update or delete on audit_event
    for each row execute function forbid_audit_change();

-- S3 second layer (ADR-07): the app sets app.patient_id per transaction from the auth context.
-- Unset means no rows. Caregiver reads via consent are not covered here yet.
do $$ begin
    if not exists (select from pg_roles where rolname = 'sahyog_app') then
        create role sahyog_app nologin;
    end if;
end $$;

alter table document  enable row level security;  alter table document  force row level security;
alter table doc_chunk enable row level security;  alter table doc_chunk force row level security;

create policy own_documents on document for all to sahyog_app
    using (patient_id = nullif(current_setting('app.patient_id', true), '')::uuid);
create policy own_chunks on doc_chunk for all to sahyog_app
    using (patient_id = nullif(current_setting('app.patient_id', true), '')::uuid);

grant usage on schema public to sahyog_app;
grant select, insert, update, delete on all tables in schema public to sahyog_app;
grant usage, select on all sequences in schema public to sahyog_app;
-- audit: app may add rows only (the trigger also blocks changes)
revoke update, delete on audit_event from sahyog_app;
