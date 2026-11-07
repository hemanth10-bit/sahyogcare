# TASKS

Legend: `[ ]` todo · `[x]` done · **C** Core · **P** Pro · **A** Architect (each tier includes the one before). Gates must pass before the next phase starts. Days follow the deck's two-week plan (p.41–42).

Tier target is **not yet chosen**; see [MEMORY.md](MEMORY.md) → Open questions. Items below are tagged so a tier can be cut from them.

## Phase 0 — Project setup (now)
- [x] Read architecture proposal and engagement deck
- [x] Create `docs/` with PRD, ARCHITECTURE, RULES, DESIGN, TASKS, MEMORY
- [ ] Choose tier (C / P / A) and record in MEMORY
- [ ] Review §15 conflicts in ARCHITECTURE with team/faculty
- [x] Scaffold repo layout (ARCHITECTURE §16), `README` that names the tier reached, one-command `docker-compose` stack (db only so far; api/worker added with the code)
- [x] Create `AI-COLLABORATION.md` and PR template with the AI-collaboration note and PHI checklist (C)
- [ ] Core decisions are settled in [DECISIONS](DECISIONS.md); this plan follows them (Core, OpenRouter, Cloudflare embeddings, free-tier hosting, ~500-PDF corpus)
- [ ] Accounts and secrets, in a git-ignored `.env` plus each host's secret store, never in chat or the repo: OpenRouter key · Cloudflare account + API token · Supabase project · Kaggle token · Vercel account
- [x] Dependency pins verified against PyPI, lock resolves on 3.12 ([ADR-14](adr/ADR-14-dependency-pins.md)); interrupt/resume repro passes on local Postgres; changelog/issue review still open
- [ ] Hosting smoke tests before building on them: `create extension vector` on Supabase; Cloudflare `bge-m3` test call confirms 1,024 dims; a Vercel hello-world (`/api/health`) confirms function size, cold start and timeout; Tesseract runs only locally/compose (ADR-15)

## Lane 1 — Platform (2026-10-31)
- [x] ADR-15 Vercel + Supabase; `docs/API-CONTRACT.md`
- [x] LLM adapter (fake + OpenRouter, cap, fallback), embedder (fake + Cloudflare), db scope helper, checkpointer factory
- [x] FastAPI app: health, stub-OTP login, bearer auth, idempotency helper, trace id, CORS, lane router mounting; tests
- [x] Compose `api` service, `vercel.json`, `api/requirements.txt`, `infra/DEPLOY.md`
- [ ] Human: create Supabase project, run migrations, set Vercel env vars, deploy, smoke `/api/health` (see `infra/DEPLOY.md`)
- [ ] Verify Vercel installs from `api/requirements.txt` and the bundle fits

## Phase 1 — Discovery (days 1–2)
Gate: discovery closes on the checklist below.
- [x] **D1** Automation ladder: 13 client tasks + 7 found, each on a rung with 4 answers, in [task-cards.md](task-cards.md). Draft; confirm after D2 (C)
- [ ] **D2** Post 10 discovery questions in the client thread (≤ 3 from the deck's list); log answers into assumptions (C)
  - [ ] Q1 misrouted specialties → crosswalk / first evals
  - [ ] Q2 night-time chest pain → red-flag list and escalation
  - [ ] Q3 who may read a record besides the patient → consent model
  - [ ] Q4 where identified data may live → on-prem / private / hybrid
  - [ ] Q5 source of truth for appointment book → write vs propose holds
  - [ ] Q6 what the doctor does when the draft is wrong → interrupt/edit loop
  - [ ] Q7 stock refresh and staleness → cache lifetime, adapter
  - [ ] Q8 AI budget per consultation → model routing
  - [ ] Q9 incident owner → audit trail, review queue, escalation
  - [ ] Q10 what makes the CMO switch it off in week one → first demo and guardrail
- [x] **D3** Assumptions register: 12 rows in [assumptions.md](assumptions.md). Draft; owners are roles until pods form (C)
- [ ] Data inventory with exact row counts and licences for every source (C)
- [ ] Repo scaffolded and formatted (C)

Discovery closes when: D1 ✔ · D2 ✔ · D3 ≥ 8 rows ✔ · inventory ✔ · repo ✔.

## Phase 2 — Data estate (days 3–4)
Gate: every transformation has its passing check.
- [ ] Load the five public sources into Postgres; record counts before/after with drop reasons (C)
  - [ ] No-Shows (110,527): fix ages/dates, rename target to `attended`
  - [ ] Medical Transcriptions: normalise to 38 specialties, strip headers, scrub names (Presidio); eyeball 50 notes
  - [ ] Disease-Symptom: melt to long, hand-checked condition→specialty crosswalk
  - [ ] A-Z Medicines: parse prices, group by composition, regex pack-size + LLM fallback (95% agree on 200 rows)
  - [ ] Healthcare Dataset: encounter history only; fix date order to zero violations
- [x] Migrate the entity model (ARCHITECTURE §7) incl. Clinic, AuditEvent, capacity-based Slot, unique idempotency key (C). `data/migrations/0001_core.sql`, runner `data/migrate.py`, 8 invariant tests in `data/tests/`. Not yet on Supabase; caregiver-consent reads not in RLS yet
- [~] Generated layer v1 (Core slice done by Lane 2: 58 doctors, 3,480 slots, 10 patients + consents, 30 report PDFs via `data/load_all.py`; full 500 / ~480k / ~500 PDFs and 300 transcripts still open): 500 doctors, ~480k slots (plain code, no LLM), **~500 report PDFs** (cut from 2,000 to fit Supabase's 500 MB, ADR-13), 300 transcripts. Check the slot table's size against the cap first; trim the slot window if needed. Seeded, schema-validated, `synthetic = true` (C)
- [ ] **D4** 14 data contracts under `docs/data-contracts/`, class column signed off by compliance (in role) (C)
- [ ] **D5** Sizing redone with own counts; 3 "enough" checks pass (≥ 5 candidate chunks per eval case, ≥ 10 doctors per specialty, slots every working day per clinic) (C)

## Phase 3 — Architecture and evals (day 5)
Gate: evals exist, graph code does not yet.
- [ ] Architecture pack v1: context, container, W1 graph, ADRs 1–3 (C)
- [ ] ADRs: deployment option (D6 draft), LLM wrapper, stock adapter interface (C)
- [x] W1 eval set: 30 cases in `evals/sets/w1.jsonl` (draft, needs clinician + Hindi-English review); structural tests in `evals/test_sets.py`. Runner that scores a graph against it comes with W1 (C)
- [~] W2 eval set: 16 cases in `evals/sets/w2.jsonl`, now keyed to the real manifest (another-patient, foreign doc id, out-of-record, 3 red-team PDFs); the runner uploads the PDFs and scores them. 16/16 in-process with the offline LLM (retrieval/scoping check, not answer quality); 30 still to reach and a real-model run still to do (C)
- [x] Eval runner `uv run python -m evals.run` (`--api`/`--inproc`/`--dry-run`, negative controls, gates exit 1) (C)
- [x] Static web pages `web/` (find doctor, my records, `?mock=1`) (C)
- [ ] Pre-mortem filed (6 failures with signal/detector/response) (C)
- [ ] Rule engine red-flag list drafted from D2-Q2 (C)

## Phase 4 — W1 Find my doctor (days 6–7)
Gate: red-flag recall 100% on the set.
- [ ] FastAPI skeleton, OIDC/OTP auth context, idempotency middleware, gateway rate limits (C)
- [x] Postgres checkpointer wiring; graph compiled at start-up (C) — W1 graph takes any checkpointer; resume on a fresh instance tested against Postgres. Lane 1 still owns the shared factory and app start-up (`services/scheduling/api.py` builds lazily on first request)
- [x] Red-flag rules node (deterministic) + ER handoff + emergency-desk ticket (C) — recall 9/9 on the set; rules are agent-drafted, **unreviewed**; ticket is an `audit_event` row until a ticket table exists
- [x] Specialty match node against validated crosswalk; confidence < 0.6 clarify logic (C) — uses a small agent-drafted fixture crosswalk until `data.specialties` lands
- [x] Shortlist tool loop (doctors, slots, risk); present options; `interrupt()` for patient choice (C) — doctors and slots only; no risk tool
- [x] Booking tool: single transaction, unique slot, SMS (mock gateway) (C)
- [x] Patient wording guardrail node (C)
- [ ] Language-detect node (assumption D3-3) (P)
- [ ] Traces on every run, first red-flag recall measurement, week-one status note to client thread (C)

## Phase 5 — W2 My records (days 8–9)
Day 8: sealed change request arrives. Run the two-hour re-plan, record ADR, tell the client the same day, add its cases to evals before code.
- [ ] Two-hour re-plan + ADR (C)
- [x] (Lane 4, branch worktree-agent-a33256ecdab84bd70; Postgres `ingest_job` table, in-process worker; OCR optional) Ingest graph on queue worker: parse + OCR fallback → PHI tag → chunk → batched embeddings (cached by hash) → pgvector HNSW → link to patient; status endpoint (C)
- [x] (Lane 4) Ask graph: scope guard → SQL-filtered retrieval → grade context → cited answer → safety check → hand-off (C)
- [~] (Lane 4) Consent table + expiry enforcement done as a single row check; caregiver flow deliberately not built (C)
- [x] (Lane 4) AuditEvent on every record read (actor, role, purpose, record, time, trace id) (C)
- [x] (Lane 4; negative control run) Foreign-doc-id check; red-team PDF test passes and **fails when filter is removed** (C)
- [ ] Async parallel ingest with `Send` + bounded pool (A)

## Phase 6 — Depth days (days 10–11)
- [ ] **W3 Scribe** (P): STT client; speaker segmentation; SOAP draft with JSON schema; medicines extraction; stock tool; `interrupt()`; resume with `Command`; reject-redraft; parked-draft queue; versioned notes with edit history and hash; audio lifecycle + purge job + audit event
- [ ] Transcript-grounding check (no invented molecules) (P)
- [ ] W3 eval set: 40 cases (overlap, brand vs generic, class without molecule) (P)
- [ ] CSVStockAdapter behind MCP inventory interface; stock age + unknown-when-stale (P)
- [ ] Egress scrubber on the LLM adapter; token map on-prem; replay 200 payloads → 0 hits (P)
- [ ] Model routing small/large with tested fallback; retries, timeouts, circuit breaker; Redis slot cache (P)
- [ ] MCP tool server exposing scheduling + stock (A)
- [ ] Load test at 1,400 requests/hour with p95s on screen (A)
- [ ] Hybrid deployment ADR with egress boundary implemented (A)
- [ ] One roadmap extension built; other four as one-paragraph proposals (A)
- [ ] Core pods: harden W1 and W2, traces on every run (C)

## Phase 7 — Assurance (day 12)
- [ ] Full eval run; report with measured figure for every PRD §7 metric (or the reason it's missing) (C)
- [ ] ≥ 80 eval cases with judge calibrated on 20 human-graded samples (P)
- [ ] Cost sheet from real traces, formula shown, price-list date recorded (P)
- [ ] **D6** deployment ADR (rescored with Gate-2 answers; switch trigger named) (P)
- [ ] **D7** threat model: 5 rows from ARCHITECTURE §14 + one per remaining STRIDE class (P)
- [ ] Observability view: p95s, red-flag rate, review queue, edit distance (C: basic; P: full)
- [ ] Reread the pre-mortem; any failure without its signal firing goes in the memo (C)

## Phase 7b — Free-tier cloud deployment (start in week one, finish by day 12)
Deploy a thin slice early, then redeploy each phase, so hosting surprises show up on day 3, not day 13. Stack: Cloudflare Pages + Render free + Supabase free (ADR-13). Local Docker Compose stays the dev path.
- [ ] Supabase: project created, pgvector enabled, schema migrated, row-level security on, DB reachable **only from the backend** (no browser access) (C)
- [ ] Database size budget: measure after each load against the 500 MB cap; purge finished jobs and old checkpoints (30 days) automatically (C)
- [ ] Render: backend container (FastAPI + in-process job loop) deployed from the repo; secrets set in the host; health endpoint (C)
- [ ] Cloudflare Pages: static frontend deployed; points at the Render API URL; CORS limited to that origin (C)
- [ ] Keep-warm plan for the demo: Render sleeps after 15 min idle and takes about a minute to wake, and Supabase pauses after a week idle. Wake both before the recording and before the steering review (C)
- [ ] Measure p95 latencies **warm and cold**; report both with the hosting caveat (C)
- [ ] Residency note in README, memo and demo: free tiers are not shown to be India-resident; demo data is public or synthetic only (C)
- [ ] One-command deploy notes in `infra/` (what is manual, what is scripted) (C)
- [ ] Fallback if a free tier changes or blocks: run the demo from local Docker Compose; record the demo from whichever works (C)

## Phase 8 — Memo, demo, submission (days 13–14)
- [~] One-page executive memo that opens with the business result (C): `memo/MEMO.md` drafted, measured figures are `TODO-MEASURE`
- [~] Six-minute demo script drafted in `memo/DEMO-SCRIPT.md`; recording still to do. Six-minute demo recording: booking, cited answer, and for Pro a signed stock-flagged note; nobody narrates over the playback (C)
- [ ] Repo hygiene: no secrets or identified data; README names tier; one command starts the stack (C)
- [ ] `AI-COLLABORATION.md` complete, one entry per PR, including one concrete time the agent was wrong (C)
- [ ] PR to cohort repo; non-code artefacts to Discussions; book steering review within 48 h (C)
- [ ] Prepare defence: one node, one decision, one failure; eight architect questions (deck p.50) (C)

## Definition of done (per epic)
Acceptance criteria from PRD §5 pass as tests · eval cases added · trace visible · audit rows written · RULES S1–S10 untouched or ADR'd · TASKS and MEMORY updated.

- [x] E2-3 front desk queue and overrides (Lane 3/1): `/desk` API, `desk_ticket` (0009), `web/front-desk.html`, staff role from `app_metadata`, audit per patient viewed. See ADR-17. Not built: patient notice on override, tickets assigned or annotated, audit viewer.
- [x] Patient "My appointments" (Lane 1/5): `GET /appointments`, `web/my-appointments.html`; tests `api/tests/test_appointments.py` (incl. scope: fails with the patient filter removed) and `web/tests/test_browser_appointments.py`. Not built: cancel or reschedule by the patient, reminders, marking visits attended.

- [~] W3 scribe (outside Core, owner-requested 2026-11-05): done locally: ADR-20, 40-case set and runner, migration 0011, formulary and stock seed, grounding, stock flags, doctor review and sign, pharmacy desk, patient visit notes, doctor and pharmacist logins. 2026-11-06: pharmacy confirm/decline before the doctor signs (ADR-20 addendum 2, migration 0012, cases 41-46) and speech-to-text through Cloudflare Whisper (fake locally) built. Next: try Whisper for real on synthetic dictation and measure drug-name errors, run a real model on the 46 cases, scrubber (S8), retention job for transcripts (S9), clinician and pharmacist review.
- [x] Public medicine reference (Lane 2): NLEM 2022 as CSV with transform and tests; inventory recorded. Not done: official-source verification, a formulary table seeded from it for the scribe, brand-to-molecule mapping.
- [~] Observability (Lane 1, owner-requested 2026-11-06): Langfuse tracing built and tested against an in-memory exporter (ADR-21). Next: create the Langfuse project, set the keys in Vercel and `.env`, run `python -m services.agent.tracing`, look at real traces, decide on alerts and whether a payload switch for synthetic data is wanted.
