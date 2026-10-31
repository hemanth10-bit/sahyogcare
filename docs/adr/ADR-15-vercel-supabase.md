# ADR-15: Frontend and API on Vercel, database on Supabase

- **Status:** accepted for this build (2026-10-31). Supersedes the hosting part of ADR-13 (Cloudflare Pages + Render). Local Docker Compose stays the dev baseline.
- **Decision:** static frontend (`web/`) and the FastAPI app (`api/index.py`, served as a Vercel Python function) on Vercel. Postgres with pgvector and RLS on Supabase.
- **Why:** one fewer host to run for a two-day build; Vercel gives previews and a single deploy; Supabase already carries Postgres, pgvector and RLS, which S3 relies on.
- **Consequences**
  - Vercel Python functions have no Tesseract and short timeouts (10 s on Hobby). **OCR and PDF ingest run only locally or in compose**, against the same `DATABASE_URL`. On Vercel, `/w2/documents` stores and queues.
  - Supabase's pooler in transaction mode shares server connections between clients. Patient scope must be set with `select set_config('app.patient_id', %s, true)` inside a transaction (`services/agent/db.py: patient_scoped_conn`), never with a session-level `SET`. A test asserts the setting does not outlive the transaction.
  - Prepared statements are disabled in the helper (`prepare_threshold=None`) for the same reason. The LangGraph checkpointer needs a session-capable connection (direct or session pooler).
  - In-process state (idempotency replay, LLM daily cap) is per warm instance on serverless. DB unique keys stay authoritative; the cap is a floor, so also set a spend limit on the OpenRouter key.
  - Bundle size: Presidio/spaCy and pytesseract are excluded from `api/requirements.txt`.
  - The residency caveat is unchanged: these tiers are not shown to be India-resident; acceptable only because data is public or synthetic.
- **Not changed:** S1 to S10. RLS migration is unchanged; the app switches to role `sahyog_app` per transaction so policies apply.
- **Revisit if:** the function bundle exceeds Vercel's cap, p95 cannot fit in the timeout, or the OCR queue needs a hosted worker.
