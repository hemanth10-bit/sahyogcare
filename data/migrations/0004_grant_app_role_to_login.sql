-- On Supabase the API connects as `postgres` (via the pooler) and must be able to
-- `set local role sahyog_app` so RLS applies. The role was created by a different admin user in
-- 0001, so `postgres` was not a member. No-op on plain Postgres where `postgres` does not exist.
do $$ begin
    if exists (select from pg_roles where rolname = 'postgres')
       and not pg_has_role('postgres', 'sahyog_app', 'member') then
        grant sahyog_app to postgres;
    end if;
end $$;
