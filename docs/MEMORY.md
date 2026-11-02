# MEMORY — Project state, decisions and context

Living file. Read at the start of a session; update in the same change as the work. Keep entries short and dated.

## Snapshot (2026-10-29)

- **Phase:** 0 — docs scaffolded; no code yet; git not initialised.
- **Tier:** **Core** chosen (≈ 38 h). All 13 architecture decisions resolved; see below.
- **Sources:** `Technical Architecture Proposal_ Sahyog Care Companion System Design and Governance.docx`, `24_Sahyog Care Companion Engagement.pptx` (56 slides). Also `~/Downloads/Sahyog_Care_Companion.mp4`, not reviewed.
- **Client/people/figures are fictional.** Library versions and datasets were verified by the deck author on 21 Oct 2026, not by us.

## Decisions log

| Date | Decision | Why | Revisit if |
|---|---|---|---|
| 2026-10-29 | `docs/` structure = PRD, ARCHITECTURE, RULES, DESIGN, TASKS, MEMORY | User-specified layout | — |
| 2026-10-29 | BRD content lives inside PRD §2 rather than a separate file | Layout has no BRD slot; avoids duplication | A separate stakeholder audience needs it |
| 2026-10-29 | Docs only; no code scaffold yet | Request was the doc structure + PRD | Tier chosen |
| 2026-10-29 | Working assumption: **hybrid** deployment (identified data in-region, de-identified LLM calls) | Matches residency + model-access constraints | D2-Q4 answer, or de-ID degrades SOAP quality → on-prem model |
| 2026-10-29 | ABHA linking treated as extension; OIDC + OTP is core | Deck p.33 | Client insists on ABDM in v1 |
| 2026-10-29 | Consent enforced on `expires_at`, not on a stored status | Stored status can go stale | — |
| 2026-10-29 | Doctor directory = 500 | Deck's slot arithmetic (500 × 16 × 60 = 480k) | Faculty clarifies |

## Core build decisions (2026-10-29; full trade-offs in [DECISIONS](DECISIONS.md))

Tier: **Core** (W1 + W2, D1–D5, 30 evals per workflow). LLM via **OpenRouter** (small model, OpenAI-compatible adapter, **$5/day cap**, fake client for tests). Data: **Kaggle sets + generated layer**, corpus **~500 PDFs**. Embeddings: **Cloudflare Workers AI `bge-m3`**. Hosting: **Vercel (web + FastAPI function) + Supabase** per [ADR-15](adr/ADR-15-vercel-supabase.md) (supersedes Cloudflare Pages + Render); Docker Compose for local. Bookings in our own store. Red flags: rules first, LLM escalate-only (**not clinically validated**). Isolation: SQL filter + RLS. Auth: own token issuer, **stub OTP**. Queue: Postgres job table. OCR: local Tesseract. Runtime: LangGraph + Postgres checkpointer, **Python 3.12 via uv**. Build order: evals first, minimal UI.

**Demo caveat to repeat in memo:** free cloud tiers are not shown to be India-resident, so the residency mandate is not claimable; this is acceptable only because all data is public or synthetic.

**Credentials needed from the user (none exist yet; never commit):** OpenRouter key · Cloudflare account + API token · Supabase project · Kaggle token · Vercel account (Render no longer needed).

## Key facts to remember

- Red-flag recall must be **100%** and scope leaks **0**: either failing blocks a release.
- Nothing clinical persists before a doctor signs; unsigned = `draft`.
- Only de-identified text leaves; token map stays on-prem.
- Audio deleted ≤ 24 h (audit event); audit kept 1 year; checkpoints 30 days.
- Peak 1,400 req/h; p95 targets: triage < 4 s, record answer < 8 s, note draft < 20 s.
- Scoring: Problem understanding & design 20 · Implementation 40 · Eval & responsible AI 25 · Communication 15. **AI-collaboration log is a pass/fail gate.**
- Day 8: sealed change request. Plan the two-hour re-plan in advance.
- Steering review: 6 min demo + 5 min technical defence (reviewer picks a node, a decision, a failure) + 9 min ADRs and change request.

## Source conflicts (don't resolve silently)

Full table in ARCHITECTURE §15. Highlights needing an owner/answer:
1. "1,400-doctor split" (deck p.19) vs 500 doctors elsewhere.
2. ABHA: core (docx) vs Architect extension (deck).
3. English-only release vs mixed Hindi-English intake assumption.
4. "Ambient scribe" (docx) vs dictation (deck); confirm with D2-Q6.
5. 1,400 req/h applies to bookings only, or to all traffic?
6. Deck says 12 client tasks; ARCHITECTURE §5 lists 13. Task cards count 13.
7. Deck footers say "FHIR is optional"; docx treats HIS as a hard dependency.

7. Hosting: ADR-13 / Core decisions say Cloudflare Pages + Render, but the Lane 5 brief says Vercel (static `web/` + `/api`) + Supabase. Web pages are host-neutral (API base is `/api` or `?api=`); the memo names Vercel and Supabase per the brief. Needs an owner decision.
8. Lane 5 brief's W2 case shape (`patient_id`, `question`, `expect{refused,...}`) differs from RULES D's per-case fields (`input`, `must_not`...). `w2.jsonl` keeps both: the brief's top-level fields plus `must_not`, `tags`, `source`, `added_by`, `version`.

## Open questions

- Which tier is the team targeting?
- Team size and who is FDE lead this week (rotates weekly)?
- Is the cohort repo / Discussions thread already set up, and where?
- Which LLM, STT and embedding vendors/models are available to us (in-region requirement)?
- Does the client's DESIGN need brand assets? (None provided.)
- Does the `.mp4` in Downloads add requirements beyond the docx and deck?

## Glossary (short)

FDE forward-deployed engineer · PRD-lite short requirements doc · ADR architecture decision record · HITL human in the loop · Interrupt: LangGraph pause awaiting a human · Checkpointer: persists graph state per step · Scope leak: answer using data the caller may not see · Identified data: health data tied to a person · SOAP: Subjective/Objective/Assessment/Plan · p95: latency 95% of requests beat · DPDP: India's Digital Personal Data Protection Act · ABDM/ABHA: Ayushman Bharat Digital Mission / health account · FHIR R4: HL7 record-exchange standard · MCP: Model Context Protocol · IPD: inpatient department.

## Pointers

- Requirements → [PRD](PRD.md) · Technical design → [ARCHITECTURE](ARCHITECTURE.md) · Rules → [RULES](RULES.md) · UX → [DESIGN](DESIGN.md) · Plan → [TASKS](TASKS.md)
- Deck page map: context 3–7 · D1–D3 8–10 · requirements 11–16 · data 17–22 · architecture 23–31 · platform & risk 32–36 · ways of working 37–39 · delivery 40–44 · assurance 45–47 · acceptance 48–51 · roadmap/annex 52–56 (page numbers are the deck's own "N / 56" footer).

## Session log

- 2026-10-29: Read both sources; created the six docs; flagged ten source conflicts.
- 2026-10-30: Repo scaffolded (layout §16, git init on `main`, .gitignore, .env.example, compose with pgvector, README, AI-COLLABORATION.md, PR template). No dependency pins yet (RULES §E). Waiting on accounts/secrets for the smoke tests.
- 2026-10-30: Drafted D1 task cards (13+7) and D3 assumptions (12 rows); `pyproject.toml` + `uv.lock` on Python 3.12 (ADR-14). **openai held at 1.109.1** because ragas 0.4.3 needs openai<2. Tesseract binary not installed locally (`brew install tesseract`).
- 2026-10-30: Entity model migrated locally (14 tables, RLS on document/doc_chunk via `app.patient_id`, signed-note and audit triggers, HNSW). `doc_chunk.patient_id` denormalised from document on purpose (S3 filter without a join). RLS test fails when RLS is disabled (checked). Booking capacity is enforced in the booking transaction, not the schema. Apply with `uv run python data/migrate.py`.
- 2026-10-30: W1 eval set drafted (30 cases: 8 routing, 3 two-specialty, 3 Hindi-English, 2 low-confidence, 9 red-flag incl. `w1-017`, 3 wording/injection, 2 booking). Specialty labels are slugs pending the crosswalk. Labels are agent-written, **not clinically reviewed**; Hindi-English wording unchecked by a fluent speaker.
- 2026-10-31 (Lane 1): Hosting moved to Vercel + Supabase (ADR-15). Added `docs/API-CONTRACT.md`, `api/` (FastAPI, HMAC token auth, idempotency helper, lane routers mounted via `build_router(get_patient_id)` at /w1 and /w2, tolerant of absence), `services/agent/` (llm, embed, db, checkpointer), compose `api` service, `vercel.json`, `infra/DEPLOY.md`. OCR only local/compose; scope uses `set_config(..., true)` in a transaction. Idempotency replay store is in-process (DB unique keys are the guard). Not verified: Vercel install from `api/requirements.txt`, function size, 10 s timeout. Deviation: contract unchanged, but added dev dependencies `httpx` and `python-multipart` as explicit pins (already in the lock).

- 2026-10-31 (Lane 2): `data/specialties.py` = 18 slugs + keyword crosswalk (**unreviewed by a clinician**; covers all 12 slugs in w1.jsonl). `data/load_all.py` migrates, seeds and generates in one command: 58 doctors (>=3 per specialty; full plan is >=10), 3 clinics, 3,480 slots (10 working days from 2026-11-02, 30 min, capacity 1), 10 patients with a self-consent each (grantee = patient; schema has no user table), 30 report PDFs + `data/synthetic/reports/manifest.json` (3 image-only labs, 3 injection, 1 cross-patient). IDs are uuid5, so the manifest patient_ids match the DB. PDFs are committed (0.3 MB). No `document` rows are seeded: ingest creates them. Tesseract still not installed, so the OCR path is untested here. No new dependencies.

- 2026-10-31 (Lane 3, W1): `services/scheduling/` built: red-flag rules, specialty match (crosswalk then LLM via adapter), shortlist + `interrupt()`, booking transaction (row lock on slot, capacity count, idempotency key, audit event), wording guard, FastAPI router `build_router(get_patient_id)`, in-process `evalhook.run_w1_case`. Eval set (memory backend, no model): red-flag recall 9/9, all 30 cases pass, specialty 17/17. **Caveat:** the fixture crosswalk was written while looking at these 30 cases, so 17/17 is optimistic; re-measure on the Lane 2 crosswalk and fresh cases. Red-flag rules, crosswalk and wording lists are agent-drafted and **unreviewed**.
  - Assumptions: `specialty.name` holds the slug; `services.agent.db.conn`, `checkpointer.get_checkpointer`, `llm.get_llm_client` have the shapes named in the Lane 3 brief (all optional, with fallbacks); emergency-desk ticket is an `audit_event` row (no ticket table in 0001); front-desk handoff has no queue row yet; `/triage` has no idempotency key (only the ticket is deduplicated per session).
  - Not done: language-detect node (Pro), risk tool, front-desk queue, SMS is mock only.

- 2026-10-31 (Lane 4, W2): `services/records/` built: ingest (pypdf, optional Tesseract, regex PHI tag, page-aware chunks, in-memory hash-cached embeddings), ask graph (LangGraph), audit row per document read, consent expiry check, `/w2` router, `evalhook.run_w2_case`. 35 tests pass against a throwaway pgvector DB; scope-leak tests fail when both the SQL filter and RLS are removed. Needs from others: `ingest_job` DDL (in `services/records/schema.py::ensure_schema`) should become a numbered migration (Lane 2); `python-multipart` is only transitive and should be pinned (Lane 1); shared `db.patient_scoped_conn` must `set local role sahyog_app` or a superuser connection bypasses RLS. Not built: caregiver flow, Presidio, `Send` parallel ingest. Safety wording rules are agent-written and unreviewed.

- 2026-10-31 (Lane 5): `evals/sets/w2.jsonl` (16 draft cases, placeholder ids `pt-001`/`pt-002`, `doc-A-*`/`doc-B-*`), `evals/run.py` + `evals/mock_server.py` (dry-run proves plumbing only; mock answers come from each case's own `expect`), `web/` (no build; `?mock=1`), `memo/MEMO.md` and `memo/DEMO-SCRIPT.md`. Every measured figure in the memo is `TODO-MEASURE` until a real run. Run files in `evals/runs/` are git-ignored.
- 2026-10-31: Merged five lane branches into main; fixed cross-lane seams (row factories, crosswalk shape, root test conftest with a throwaway DB, runner shape). W2 eval set rebuilt on the real manifest; runner preloads PDFs. Added migration 0002 for `ingest_job`. W2 eval exposed three guard gaps (dose-change asks, named other people, "patient named in my report"), fixed in `services/records/safety.py` with tests. `evals.run --inproc --set all`: W1 30/30, W2 16/16, recall 100%, scope leaks 0 **with the offline LLM**; real-model quality and the Vercel/Supabase deploy are unmeasured.

- 2026-11-02 (Lane 1, hosting): Supabase project `sahyog-care-companion` (ref qegbxamivrzwvijqlzyw, Mumbai) created; migrations 0001-0003 applied via the connector. 0003 added after the security advisor flagged 14 tables readable through Supabase's REST API (anon grants, no RLS). Seed and Vercel deploy still pending the user's DATABASE_URL and `vercel login`. Source conflict still open: ADR-13 and older notes say Cloudflare Pages and Render; ADR-15 says Vercel and Supabase.
- 2026-11-02 (Lane 1, hosting): Supabase seeded; migrations 0004/0005 added (the `postgres` login could not `set role sahyog_app`: PG16 membership had set_option false). Verified by a real role switch on Supabase, then `evals.run --inproc --set all` PASS there. Direct host is IPv6-only; use the pooler.
- 2026-11-02 (Lane 1/4): W2 eval passes 16/16 on Supabase with Cloudflare bge-m3 embeddings and anthropic/claude-haiku-5.5 (answer quality still not judged; no calibrated judge). The real model exposed a false positive in `safety.DIAGNOSIS` ("if you have questions"); narrowed with tests. Single-call latency measured at about 2.5 s for a one-chunk prompt; full-pipeline p95 not measured.
- 2026-11-02 (Lane 1, hosting): first Vercel deploy built and connected to Supabase (`/health` db:true) but `/api/*` and `/` returned 404: the `/api/(.*)` rewrite made the app see `/api/index.py`, and `outputDirectory: web` was not served. Fix: no rewrite, the app serves `web/` itself (StaticFiles mounted last, `includeFiles: web/**`), `/api` prefix still stripped in middleware. Vercel path handling cannot be reproduced locally; verified only on the deployed URL.
- 2026-11-02 (Lane 1/3, hosting): live W1 triage 500ed on Vercel: `services/scheduling/api.py::_default_checkpointer` called Lane 1's `checkpointer` (a sync @contextmanager) and passed the result to LangGraph (TypeError). Unit tests never reached it (they inject a saver). Now only a real `BaseCheckpointSaver` is accepted, else the async Postgres saver; pool capped at 2. Checkpoint tables created on Supabase up front and RLS enabled (0006). Whether the async saver works over the transaction pooler is checked on the deployed URL, not locally.\n- 2026-11-02 (Lane 1/5, hosting): login on the deployed pages failed with `invalid fields: body.patient_id`: `web/app.js` offered placeholder ids (`pt-001`) that only the mock accepts. Added `GET /demo/patients` (synthetic rows only, no auth, stubbed-OTP era; remove before real data) and the pages load it. Not covered by earlier tests: no test drove the real pages against the real API.\n- 2026-11-02 (Lane 5, hosting): browser upload failed with `Send an Idempotency-Key header` (page sent none; my curl checks had added it by hand) and the page polled for `indexed` while the API reports `ready`/`needs_ocr`. Fixed in `web/app.js`; `evals/test_web_contract.py` ties the page to those rules. Still no browser-driven test of the pages.\n- 2026-11-02 (Lane 5): `web/tests/test_browser_pages.py` drives both pages in headless Chromium against the real app, a seeded throwaway DB and the offline LLM/embedder (login list, upload then cited answer, diagnosis hand-off, scanned PDF message, red flag, shortlist and booking). Verified to fail on the earlier page versions (login bug: all 6; upload bugs: the 2 upload tests). Not covered: real model, Vercel, mobile layout, accessibility.\n- 2026-11-02 (Lane 4): from a user screenshot (answer named two other people and printed chunk ids): not a scope leak (all four cited documents belonged to the signed-in patient, who had uploaded Meera's and Farida's PDFs into their own account, Meera's three times). Decisions: warn, not block, on a report naming someone else (`UploadResponse.notice`); identical bytes by the same patient reuse the existing document (migration 0007, partial unique index, failed/needs_ocr excluded so retries work); chunk and document ids are scrubbed from answer text and source chips show `Source N`. Name check only works on text-layer PDFs; scanned reports cannot be checked.\n- 2026-11-02 (Lane 1/5, auth): ADR-16. Patients sign up and log in through Supabase Auth (browser -> GoTrue REST; API verifies the bearer token with Supabase, caches 60 s, maps the user to a patient row on first sign-in, `synthetic=false`). Stub login and `/demo/patients` return 404 whenever the mode is supabase, which is the default on Vercel. Source conflict logged: ADR-08 (stub issuer) is superseded for deployed sites by ADR-16. Seeded demo patients are unreachable on the deployed site. Not built: password reset, MFA, account deletion, custom SMTP. Tested with a fake Supabase (API and browser); the real service is only checked on the deployed site.\n- 2026-11-02 (Lane 1, hosting): live upload failed with the generic error. Vercel log: `Task timed out after 10 seconds`, after `Runtime dependencies installed in 2.93s` (99 packages incl. spaCy, from presidio-analyzer in `pyproject.toml`; Vercel ignores `api/requirements.txt`). Fix: presidio-analyzer, langfuse, pytesseract moved to optional extras (nothing imports them), `maxDuration` 60. DEPLOY.md had flagged this exact risk as unverified. Cold-start time after the change: see the next entry.\n- 2026-11-02 (Lane 4): two live uploads were left `processing` for good by the 10 s timeout, and the new duplicate rule would have handed the dead job back on every retry. `ingest._revive_if_stuck`: a queued/processing job idle for 2 minutes with its payload still stored is re-queued by a retry (same bytes or same idempotency key); a job that is merely slow is left alone. Still open: nothing sweeps stuck jobs without a retry; the in-process worker cannot survive a function kill.\n- 2026-11-02 (Lane 1/3/5, front desk): ADR-17. `/desk` + `web/front-desk.html` for PRD E2-3: staff role in Supabase `app_metadata` (never `user_metadata`), tickets from the W1 graph for red flags and two-low-turn handoffs (codes only, one per session and kind), cancel and same-specialty reassign under the booking capacity lock, audit row per patient shown. Source conflict logged: emergency tickets were audit rows with no patient id (ARCHITECTURE/Lane 3 note); the desk needs the patient, so `desk_ticket` carries it while the old audit row stays. Needs a human: grant the first staff role (DEPLOY.md). Tested with fake Supabase only; real staff login untested.\n- 2026-11-02 (Lane 5, UI): Tailwind v4 CLI (`ui/`) and shadcn/ui design tokens, dark mode, motion, one accent (ADR-18). **Source conflicts:** DECISIONS row 12 and its UI note ("polished front end is out of Core") and the `app.js` header ("no build step") vs the user's request for a Tailwind and shadcn redesign; resolved by the user's instruction, presentation only, JS still has no build step (the CSS does). shadcn/ui is React-based but the pages are plain JS, so only its tokens and recipes are used. `app.js` is untouched. Open: the login box shows a stray "null" beside Log out (JS, `signedIn()` appends a null role notice).
- 2026-11-02 (Lane 5): "Admin Login" button in the header of the three patient pages -> `/front-desk.html` (login-only staff form, no "Create an account"); the desk page links back to the patient portal. It is a link to the sign-in, not a bypass: the dashboard still needs a Supabase account with `app_metadata.role = front_desk` (ADR-17). Nav links now keep `?api=` for local testing. `test_move_a_booking_to_another_time` was racy (clicked the first secondary button before the alternatives loaded) and passed three times by luck; it now waits for the alternatives.
