-- LangGraph's saver creates these tables itself (PostgresSaver.setup()) the first time W1 runs; they
-- hold the patient's triage text. Put them behind RLS with no policy so only the owner (the app's
-- login, which bypasses RLS) can read them. No-op where the tables do not exist yet: on a fresh
-- Supabase project run setup() once first (see infra/DEPLOY.md), then this migration.
do $$
declare t text;
begin
    foreach t in array array['checkpoint_migrations', 'checkpoints', 'checkpoint_blobs', 'checkpoint_writes']
    loop
        if to_regclass('public.' || t) is not null then
            execute format('alter table public.%I enable row level security', t);
        end if;
    end loop;
end $$;
