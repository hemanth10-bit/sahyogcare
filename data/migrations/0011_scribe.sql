-- Consultation scribe (ADR-20, PRD E5). Drafts live in clinical_note with status 'draft' (invisible to
-- patients and the pharmacy, S5); prescription lines are written only when a doctor signs.

-- India's National List of Essential Medicines 2022 (data/reference/nlem_2022_medicines.csv). Loaded by
-- data/seed.py. medicine_id is the lower-cased generic name; it is the key the stock feed uses.
create table formulary (
    medicine_id text primary key,
    name        text not null,
    nlem_no     text not null,
    section     text not null default '',
    levels      text not null default '',
    forms       text not null default ''
);
alter table medicine_stock add foreign key (medicine_id) references formulary;

-- One encounter per appointment. The transcript is kept so a rejected draft can be redrafted; it is
-- identified clinical text, so the retention job (not built) must clear it with the audio (S9).
alter table encounter add column transcript text;
create unique index encounter_appt on encounter (appt_id);

alter table clinical_note add column updated_at timestamptz not null default now();
alter table clinical_note add column redraft_count int not null default 0;

create table note_comment (
    comment_id bigserial primary key,
    note_id    uuid not null references clinical_note,
    comment    text not null,
    at         timestamptz not null default now()
);

-- Lines are created at signing. `molecule` is the formulary id the doctor confirmed, `said` the doctor's own
-- words. A newer signed version supersedes the lines of the older one.
alter table prescription add column molecule text;
alter table prescription add column said text;
alter table prescription add column frequency text;
alter table prescription add column duration text;
alter table prescription add column status text not null default 'pending'
    check (status in ('pending', 'dispensed', 'substituted', 'unavailable', 'superseded'));
alter table prescription add column created_at timestamptz not null default now();
create index on prescription (status, created_at);
create index on prescription (note_id);

-- What the pharmacist decided (S10: the system never writes a substitution, a person does). Append-only.
create table rx_fulfilment (
    fulfilment_id bigserial primary key,
    rx_id         uuid not null references prescription,
    action        text not null check (action in ('dispensed', 'substituted', 'unavailable')),
    detail        text,
    staff_id      text not null,
    at            timestamptz not null default now()
);

create function forbid_fulfilment_change() returns trigger language plpgsql set search_path = '' as $$
begin
    raise exception 'rx_fulfilment is append-only';
end $$;
create trigger rx_fulfilment_append_only before update or delete on rx_fulfilment
    for each row execute function forbid_fulfilment_change();

do $$
declare t text;
begin
    foreach t in array array['formulary', 'note_comment', 'rx_fulfilment']
    loop
        execute format('alter table %I enable row level security', t);
        execute format('create policy app_all on %I for all to sahyog_app using (true) with check (true)', t);
        execute format('grant select, insert, update, delete on %I to sahyog_app', t);
    end loop;
end $$;
grant usage, select on all sequences in schema public to sahyog_app;
