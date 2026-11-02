-- Link a patient row to a Supabase Auth user (auth.users.id). A soft link, not a foreign key:
-- the auth schema belongs to Supabase and does not exist on plain Postgres (local Docker, tests).
-- Rows for people who sign up are created by the API on first sign-in with synthetic = false, so the
-- demo patient list (synthetic only) never shows them. Seeded demo patients keep a null link.
alter table patient add column if not exists auth_user_id uuid unique;
