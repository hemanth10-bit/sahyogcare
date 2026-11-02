# ADR-16 Patient sign-up and login with Supabase Auth

Status: accepted (draft by agent; pending human review) · Date: 2026-11-02 · Supersedes ADR-08 for deployed sites; ADR-08's stub stays for local work and tests.

## Context
ADR-08 chose a local stub issuer (anyone who knows a patient id can sign in, OTP not checked) with a stated switch trigger: "an actual IdP in the demo -> adapter swap, validation code unchanged". The user wants patients to sign up and log in, authorised by Supabase, then use Find my doctor and My records. The stub cannot stay reachable on a public site: `/auth/login` accepts any patient UUID and `/demo/patients` lists them.

## Decision
- **Browser talks to Supabase Auth** (GoTrue REST: signup, password login, refresh, logout) with the public URL and publishable key. Passwords never reach our API. No JS dependency; `app.js` calls the REST endpoints directly.
- **API verifies the bearer token with Supabase** (`GET /auth/v1/user`), caches a verified token for 60 s, and rejects unconfirmed emails. No new Python dependency (httpx is already pinned), and revoked sessions stop working within a minute. Alternative considered: verify the ES256 JWT locally via JWKS: faster, but needs PyJWT and cryptography in the Vercel bundle and cannot see revocation.
- **Supabase user -> patient row.** `patient.auth_user_id` (soft link, migration 0008). The row is created on first sign-in with `synthetic = false`, name from the sign-up form. `get_patient_id` returns that patient id, so every scoped query and RLS policy is unchanged: S3 (scope from the verified token only, never a prompt or body) holds.
- **Mode fails closed.** `AUTH_MODE` = `supabase` or `stub`; unset means `supabase` on Vercel or `APP_ENV=prod`, else `stub`. In `supabase` mode stub tokens are rejected and `/auth/login` and `/demo/patients` return 404.
- **Public config:** `GET /config` returns the mode and, in supabase mode, the Supabase URL and publishable key (public by design). `GET /me` returns the signed-in patient's name.

## Consequences
- Seeded demo patients are unreachable on the deployed site (no login for them). They remain for local runs, tests and evals; `evals.run --api` against a deployed site no longer works (use `--inproc` or a local API).
- Email confirmation is on at Supabase. Supabase's built-in mailer is heavily rate-limited (a few emails an hour); fine for a demo, not for launch (needs custom SMTP).
- The confirmation link goes to Supabase's Site URL setting; set it to the production domain.
- **Real people can now create accounts.** The project rule is synthetic data only. Sign-up shows "use synthetic reports only", real accounts are `synthetic = false` so they never appear in demo lists, but nothing stops someone uploading a real report. Before any real data: Supabase custom SMTP, password rules, MFA, account deletion and export, a privacy notice, removal of `/demo/patients`, and a review of retention. Not built: password reset, MFA, account deletion, rate limiting beyond Supabase's own.
- One extra network call per cold token (about one Supabase round trip) on Vercel.

## Tests
`api/tests/test_supabase_auth.py` (stub tokens dead in supabase mode, user to patient mapping, unconfirmed and bad tokens, call shape and failure modes, two users cannot see each other's documents, mode fails closed) and `web/tests/test_browser_auth.py` (sign up with and without email confirmation, wrong password, log out, refresh of an expired token, another account cannot see my records). Supabase itself is faked in these; the real service is checked on the deployed site.
