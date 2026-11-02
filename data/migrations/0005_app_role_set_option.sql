-- 0004 was a no-op on Supabase: `postgres` already had a membership row, but with set_option false
-- (PG16 role options), so `set local role sahyog_app` was still refused. Grant it explicitly.
-- No-op on plain Postgres where there is no `postgres` role.
do $$ begin
    if exists (select from pg_roles where rolname = 'postgres') then
        grant sahyog_app to postgres with set true, inherit false;
    end if;
end $$;
