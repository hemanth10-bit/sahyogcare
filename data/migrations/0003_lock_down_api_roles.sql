-- Supabase publishes every public table over its REST API to the anon and authenticated roles.
-- This app talks to Postgres directly (as sahyog_app), never through that API, so close it:
-- revoke the default grants and put every table behind RLS. document and doc_chunk keep their
-- patient-scoped policies from 0001; the rest get an allow-all policy for sahyog_app only, so
-- app behaviour is unchanged. Safe on plain Postgres too (the roles are only touched if present).
do $$ begin
    if exists (select from pg_roles where rolname = 'anon') then
        revoke all on all tables in schema public from anon;
        revoke all on all sequences in schema public from anon;
        revoke all on all functions in schema public from anon;
        alter default privileges in schema public revoke all on tables from anon;
        alter default privileges in schema public revoke all on sequences from anon;
        alter default privileges in schema public revoke all on functions from anon;
    end if;
    if exists (select from pg_roles where rolname = 'authenticated') then
        revoke all on all tables in schema public from authenticated;
        revoke all on all sequences in schema public from authenticated;
        revoke all on all functions in schema public from authenticated;
        alter default privileges in schema public revoke all on tables from authenticated;
        alter default privileges in schema public revoke all on sequences from authenticated;
        alter default privileges in schema public revoke all on functions from authenticated;
    end if;
end $$;

do $$
declare t text;
begin
    foreach t in array array['specialty', 'clinic', 'patient', 'doctor', 'slot', 'appointment',
                             'consent', 'encounter', 'clinical_note', 'medicine_stock',
                             'prescription', 'audit_event', 'ingest_job', 'schema_migration']
    loop
        execute format('alter table %I enable row level security', t);
        execute format('create policy app_all on %I for all to sahyog_app using (true) with check (true)', t);
    end loop;
end $$;

alter function forbid_signed_note_change() set search_path = '';
alter function forbid_audit_change() set search_path = '';
