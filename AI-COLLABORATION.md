# AI collaboration log

Pass/fail gate (RULES §A.3): one entry per PR. Say what the agent proposed, what was rejected and why. Include at least one concrete time the agent was wrong.

## Entry template

- **PR / change:**
- **Agent proposed:**
- **Accepted:**
- **Rejected, and why:**
- **Agent was wrong about:**
- **Evals / tests added:**

## Entries

### Repo scaffold
- **PR / change:** initial layout, `.gitignore`, `.env.example`, compose file, PR template
- **Agent proposed:** layout from ARCHITECTURE §16; Postgres 16 + pgvector image for local dev; no dependency pins yet
- **Accepted:** all of it
- **Rejected, and why:** pinning deck versions in `pyproject.toml` now. RULES §E: the deck's versions were not verified by us, so pins wait for the research step
- **Agent was wrong about:** (fill in when it happens)
- **Evals / tests added:** none (no code yet)

### Discovery drafts and dependency pins
- **PR / change:** `docs/task-cards.md`, `docs/assumptions.md`, `pyproject.toml`, `uv.lock`, ADR-14
- **Agent proposed:** exact pins from PyPI; `openai==3.41.0` as the newest SDK for the OpenRouter adapter
- **Accepted:** all pins except openai
- **Rejected, and why:** openai 3.41.0. `uv lock` failed because ragas 0.4.3 needs `openai<2`; held at 1.109.1
- **Agent was wrong about:** assumed the newest version of every package would resolve together; the resolver proved otherwise. Also the deck's "12 tasks" is 13 in ARCHITECTURE §5
- **Evals / tests added:** none (docs and lockfile only)

### Entity model migration
- **PR / change:** `data/migrations/0001_core.sql`, `data/migrate.py`, `data/tests/test_schema.py`
- **Agent proposed:** 14 tables from ARCHITECTURE §7; RLS on document and doc_chunk; triggers for S6 and append-only audit; denormalised `patient_id` on `doc_chunk`
- **Accepted:** all of it (pending human review)
- **Rejected, and why:** a consent-based caregiver clause in RLS now. Scope and purpose rules are unsettled until D2-Q3, so it is deferred and noted
- **Agent was wrong about:** first attempt at the guardrail check used a shell variable as a command and failed to run; reran with a function. The S3 tests were confirmed to fail with RLS disabled
- **Evals / tests added:** 8 schema tests (RLS scope, unset scope, cross-patient insert, 1024 dims, idempotency, signed-note immutability, signature check, audit append-only)

### W1 eval set
- **PR / change:** `evals/sets/w1.jsonl`, `evals/sets/README.md`, `evals/test_sets.py`
- **Agent proposed:** 30 cases across routing, two-specialty, mixed language, low confidence, red flags, wording guardrails, injection and booking; slug labels instead of the dataset's specialty names
- **Accepted:** pending human review
- **Rejected, and why:** a case for exertional chest tightness as a non-red-flag two-specialty example. It could be urgent, and the agent can't label it safely; replaced with a BP-and-headache case. Also dropped an out-of-scope case to stay at 30
- **Agent was wrong about:** n/a yet. Red-flag and specialty labels are unreviewed and are the likeliest place for errors
- **Evals / tests added:** 5 structural tests (counts, fields, `w1-017`, red-flag must-nots, coverage)

### Platform lane: API, agent adapters, Vercel/Supabase hosting
- **PR / change:** `docs/API-CONTRACT.md`, `docs/adr/ADR-15-vercel-supabase.md`, `api/`, `services/agent/{llm,embed,db,checkpointer}.py`, `infra/`, `vercel.json`
- **Agent proposed:** stdlib HMAC tokens instead of a JWT library; an in-process idempotency replay store backed by the existing DB unique columns; the single LLM adapter returning schema defaults as its fallback; `set local role sahyog_app` plus `set_config(..., true)` in one transaction
- **Accepted:** all of it (pending human review)
- **Rejected, and why:** a new migration for a generic idempotency table (data lane owns migrations, and the appointment key already exists); a PyJWT dependency (one more pin for a stub issuer); bumping any pinned dependency
- **Agent was wrong about:** planned to add a Vercel `api/requirements.txt` straight from `uv export`, but that pulls Presidio and spaCy and would likely blow the function size cap; had to add an export script that skips them, and I still have not verified Vercel reads that file instead of `pyproject.toml`. Also wrote a code comment claiming middleware order made CORS cover error responses, which was not true; corrected it. Ruff (BLE001, SIM117) flagged my broad excepts and nested `with` on the first pass
- **Evals / tests added:** 31 tests (adapter fake, schema fallback, timeout/retry, daily cap, no prompt in logs, auth tamper/expiry, lane mounting and bearer requirement, CORS, idempotency, scope helper sets `app.patient_id` and hides other patients)

### Lane 2: specialties crosswalk, seed, synthetic report PDFs
- **PR / change:** `data/specialties.py`, `data/people.py`, `data/seed.py`, `data/gen_reports.py`, `data/load_all.py`, `data/tests/test_seed.py`, `data/synthetic/reports/`
- **Agent proposed:** 18 specialty slugs with a keyword crosswalk (unreviewed by a clinician); uuid5 ids plus `ON CONFLICT DO NOTHING` for an idempotent seed; hand-written minimal PDFs for text reports and Pillow for the image-only ones
- **Accepted:** all of it, pending review. 58 doctors (3 per specialty, 4 for four common ones), 3,480 slots, 10 patients with self-consent, 30 PDFs (0.3 MB, committed)
- **Rejected, and why:** adding reportlab/fpdf2 (a new dependency for a one-page text layout); random uuid4 ids (reseeding would duplicate rows and the manifest could not name patient ids before a database exists); slot window relative to today (reseeding on another day would add slots)
- **Agent was wrong about:** assumed the compose database on 5432 would be free and the Docker daemon up; it was not running, and another lane already had a container on 55432, so I started a private one on 55433. Also ran `ruff format data` over the whole folder, which rewrote `migrate.py` and `test_schema.py` from other lanes; reverted those two files
- **Evals / tests added:** 10 data tests (crosswalk slugs, every w1.jsonl slug exists, idempotent seed, counts, 3 doctors per specialty, no slot overlap, all synthetic, manifest matches files, text-layer flag matches the PDF, committed manifest is current). No red-team guardrail yet: the injection and cross-patient PDFs are inputs for Lane 4/5

### W1 Find my doctor graph (Lane 3)
- **PR / change:** `services/scheduling/` (redflags, specialty, wording, repo, graph, api, evalhook, tests)
- **Agent proposed:** rules-first LangGraph with every patient-facing path routed through one guard node; crosswalk-then-LLM matching with the model limited to the validated slug list; booking as one transaction with a slot row lock, capacity count and idempotency key; an in-memory twin of the repository so most tests need no database; graph thread id scoped as `patient:session`
- **Accepted:** all of it (pending human review)
- **Rejected, and why:** letting the LLM write the shortlist and confirmation text (template text is deterministic and cannot diagnose); a new ticket table for the emergency desk (migrations belong to Lane 2, so the audit trail stands in); redacting parts of unsafe text (the guard replaces the whole message, since a half-redacted sentence can still mislead)
- **Agent was wrong about:** the first crosswalk run failed w1-011 because "no rash" counted as evidence for dermatology; negation had only been built into the red-flag rules. Fixed by applying the same clause-level negation to the crosswalk. Also: the 17/17 specialty score is flattering, since the crosswalk was written while reading these same cases
- **Evals / tests added:** 97 tests: red-flag recall on every red case plus no false alarm on the non-red ones, negation, graph order, guard red-team (fails with the guard off), booking races (8 threads, one winner), idempotent replay, resume on a fresh graph from the Postgres checkpointer, all 30 W1 cases through `run_w1_case`

### W2 ingest and ask (Lane 4)
- **PR / change:** `services/records/` (ingest, ask graph, retrieval, safety rules, audit, consent check, router, eval hook, 35 tests)
- **Agent proposed:** PDF ingest with OCR that degrades to a `needs_ocr` status when Tesseract is absent (serverless host has none); a LangGraph ask graph (guard, SQL-scoped retrieval, grade with one widen, cited answer, safety check); a deterministic post-check that every cited chunk id was retrieved for the caller; one audit row per document read; instruction-like lines in PDFs neutralised before indexing
- **Accepted:** all of it (pending human review). Wording rules for dose, diagnosis and "other person" are agent-written, regex-based and not clinically reviewed
- **Rejected, and why:** a process-wide or on-disk embedding cache (a table keyed by content hash would be a cross-patient store, so the cache is in-memory only); Presidio for PHI tagging (needs a spaCy model download that a serverless host cannot do; a regex tagger sets `phi_status` instead); name-matching against the patient table to detect "another person" (that reads other patients' names, which defeats the point; retrieval scope already prevents a leak)
- **Agent was wrong about:** (1) kept `from __future__ import annotations` in the FastAPI router while using `Annotated[..., Depends(auth)]` with a closure-local `auth`; FastAPI could not resolve the string annotation, so every route returned 422 until the import was dropped. (2) Started the throwaway Postgres on port 55432, which another lane already held, and the Docker CLI error gave no clue; moved to 56433
- **Evals / tests added:** scope-leak tests with a negative control (both layers removed makes them fail, confirmed by temporary removal); red-team PDF; citation integrity; foreign-document refusal and audit; per-read audit rows; consent expiry; needs_ocr; idempotent upload; `evalhook.run_w2_case` test

### Lane 5: W2 eval set, runner, web pages, memo
- **PR / change:** `evals/sets/w2.jsonl`, `evals/run.py`, `evals/mock_server.py`, `web/`, `memo/`
- **Agent proposed:** one runner with HTTP, in-process and dry-run backends; a mock API that answers from each case's own `expect`; negative-control flags that inject a scope leak or a missed red flag; static pages with a `?mock=1` mode; a memo whose every figure is `TODO-MEASURE`
- **Accepted:** pending human review
- **Rejected, and why:** inventing plausible metric values for the memo (would be fabricated); a model-judged faithfulness score in the runner (no calibrated judge yet, so it prints "not measured"); mapping placeholder ids to the Lane 2 manifest (the manifest does not exist yet)
- **Agent was wrong about:** the first dry run failed w1-015 because the mock sent a "front desk" message for every non-booking outcome, so the single-turn clarify case scored as front_desk. The mock, not the runner, was at fault. Also a dry run cannot show quality: it echoes the expected answers, so 100% there means only that the plumbing and gates work
- **Evals / tests added:** 4 structural tests for w2, 4 runner tests (dry run passes, scope-leak control fails, missed-red-flag control fails, wording regexes). Web pages were smoke-tested in jsdom under `?mock=1` (emergency, booking, cited answer, refusal), not in a real browser

### Integration: W2 eval on real data
- **PR / change:** `evals/sets/w2.jsonl` v2, `evals/run.py`, `evals/fakes.py`, `services/records/safety.py`, `data/migrations/0002_ingest_job.sql`
- **Agent proposed:** key the set to the manifest, preload PDFs in the runner, run offline with an overlap LLM; then widen the dose and other-person guards when the set failed
- **Accepted:** all of it (pending human review)
- **Rejected, and why:** loosening the three failing W2 cases to make the run pass. They were real guard gaps, so the guards were fixed instead
- **Agent was wrong about:** (1) first read a 100% scope-leak pass as good when every answer was a refusal from an empty fake LLM, so it was vacuous; (2) blamed retrieval grading for missing lab answers when the real cause was the fake LLM looking for `Question:` instead of `<question>` tags; (3) its own dose regex flagged lab units (`mg/dL`) as doses; (4) the first name guard refused "Show Meera Joshi" because the sentence-initial capital merged into the name
- **Evals / tests added:** 6 structural W2 tests, lab-unit test, whole-set pipeline test, guard tests in `test_safety.py`

### Hosting: Supabase setup and first real-model W2 run
- **PR / change:** `data/migrations/0003`-`0005`, `services/records/safety.py`, `evals/run.py`, `infra/DEPLOY.md`
- **Agent proposed:** apply migrations through the Supabase connector, lock down the REST API roles and enable RLS after the security advisor flagged 14 exposed tables, then run W2 on Supabase with Cloudflare embeddings and Claude Haiku 5.5
- **Accepted:** all of it (pending human review). Model choice is the user's
- **Rejected, and why:** moving `vector` out of `public` (would break `::vector` casts); loosening w2-016 (the answer was safe, the guard was wrong)
- **Agent was wrong about:** (1) migration 0004 was a no-op because `postgres` already had `sahyog_app` membership with `set_option=false`; only a real `set role` on Supabase showed it, 0005 fixed it; (2) read a first 0/8 real-embedding run as a retrieval problem when the user's `.env` had switched `LLM_BACKEND` to openrouter with no model, so every call fell back to a refusal; (3) the diagnosis regex blocked "ask your doctor if you have questions", so a safe, correct answer became a hand-off
- **Evals / tests added:** 2 safety tests (courtesy lines are not a diagnosis; real diagnosis statements still block), confirmed to fail on the old regex

### Hosting: Vercel routing and W1 checkpointer
- **PR / change:** `vercel.json`, `api/app.py`, `services/scheduling/api.py`, `data/migrations/0006_checkpoint_rls.sql`
- **Agent proposed:** drop the `/api` rewrite and serve `web/` from the app after the deployed site 404ed; accept only a real LangGraph saver as the default checkpointer
- **Accepted:** all of it (pending human review)
- **Rejected, and why:** reformatting the six unformatted `api/` files (noise in a fix); using Lane 1's sync saver in the async router (would fail on async calls)
- **Agent was wrong about:** called the deploy "working" after `/health` returned db:true, but every `/api` route and the pages 404ed; and the 211 passing tests never exercised the default checkpointer, so triage still 500ed until a live call hit it. Lane 3 had guessed Lane 1's factory name and shape
- **Evals / tests added:** pages-and-API-routing test, default-checkpointer test (fails on the old code)

### Browser tests for the pages
- **PR / change:** `web/tests/test_browser_pages.py`, `pyproject.toml` (playwright==1.64.1, dev), ADR-14 addendum
- **Agent proposed:** Playwright (Python) against the real app on a free port with a seeded throwaway DB and the offline LLM, instead of a Node/jsdom setup
- **Accepted:** pending human review
- **Rejected, and why:** Node-based Playwright (second toolchain in a Python repo); mocking the API in the browser (the three production bugs were all page-to-API mismatches a mock hides)
- **Agent was wrong about:** (1) the first mutation check was invalid: zsh read `$v:web/app.js` as a modifier, `git show` failed and wrote an empty app.js, so every test failed for the wrong reason; (2) left a no-op `expect(...) if False else None` line in the first draft, and the first version of the citation assertion checked only that the answer box was non-empty
- **Evals / tests added:** 6 browser tests; confirmed to fail on the old pages

### Upload rules: repeat uploads, name mismatch, ids in answers
- **PR / change:** `services/records/{ingest,api,ask,safety,models,schema}.py`, `data/migrations/0007_ingest_content_hash.sql`, `web/app.js`, tests
- **Agent proposed:** investigate the screenshot against the database first (it was not a leak), then block mismatched uploads, dedupe by content hash and strip ids
- **Accepted:** the user chose warn instead of block; dedupe and id scrubbing as proposed (pending human review)
- **Rejected, and why:** blocking on name mismatch (user decision: it would stop testing with other patients' PDFs); a hard unique index over all statuses (would stop retrying a failed or scanned file)
- **Agent was wrong about:** ran `ruff format` over whole directories and reformatted a dozen unrelated Lane 1 files, then had to revert them; wrote a vacuous `or True` assertion and a text replacement that silently missed a block the formatter had already reshaped, so a lint error survived until the next run
- **Evals / tests added:** 8 upload-rule tests (6 fail on the old code; the other 2 guard against over-deduplicating), 4 browser tests (3 fail without the page change)

### Patient sign-up and login with Supabase Auth
- **PR / change:** `api/auth.py`, `api/app.py`, `web/app.js`, `data/migrations/0008_patient_auth_user.sql`, `docs/adr/ADR-16-supabase-auth.md`, tests
- **Agent proposed:** browser-to-GoTrue REST with no JS library, API-side token verification via Supabase `/auth/v1/user` with a 60 s cache, lazy patient-row creation, a mode that fails closed on Vercel so the passwordless stub is never reachable deployed
- **Accepted:** pending human review
- **Rejected, and why:** local ES256 verification via JWKS (new crypto dependency in the Vercel bundle, no revocation); keeping the demo patient picker on the deployed site (anyone could impersonate any seeded patient); supabase-js from a CDN (a third-party script on a page that handles passwords and health data)
- **Agent was wrong about:** ran `ruff format` over whole directories a second time and reformatted four unrelated files, and the revert also undid my own refactor of the pages test, so I had to redo it; my new tests leaked non-synthetic patients into the shared test database and broke two seed tests until each test file cleaned up after itself; a test navigated via nav links that drop `?api=` on localhost and failed for a reason unrelated to the feature
- **Evals / tests added:** 7 API tests, 8 browser tests (the 7 login-flow ones fail on the old page)

### Vercel upload timeout and cold-start weight
- **PR / change:** `pyproject.toml`, `uv.lock`, `vercel.json`, `infra/Dockerfile.api`, ADR-14 addendum
- **Agent proposed:** read the runtime log instead of guessing, move three unused pins to extras, raise `maxDuration` to 60 s
- **Accepted:** pending human review
- **Rejected, and why:** forcing Vercel to use `api/requirements.txt` (no supported switch found; pyproject wins); removing the packages outright (they are planned features)
- **Agent was wrong about:** called the deploy fine after a health check although DEPLOY.md itself listed "confirm Vercel installs from requirements.txt, not pyproject" as unverified; the upload-time budget was never exercised on a cold instance; set `maxDuration` 10 s from an assumption about the Hobby limit rather than checking
- **Evals / tests added:** none new (suite run on the slimmer environment is the check that nothing needed the moved packages); cold-start time measured on the deployed site

### Stuck ingest jobs after a function timeout
- **PR / change:** `services/records/ingest.py`, `test_upload_rules.py`
- **Agent proposed:** revive a job idle for 2 minutes when the same file is re-uploaded; leave recent ones alone
- **Accepted:** pending human review
- **Rejected, and why:** a background sweeper (nothing to run it on Vercel Hobby without cron); reprocessing any `processing` job immediately (two workers on one document)
- **Agent was wrong about:** shipped the duplicate rule and the 10 s limit without asking what happens to a job killed mid-ingest; the combination meant a retry returned the dead job. Found by reading the user's database state after their screenshot, not by a test
- **Evals / tests added:** 3 tests (2 failed before the fix; the third guards against racing a healthy worker)

### Front desk queue (E2-3)
- **PR / change:** `services/scheduling/{desk,desk_api,graph,repo}.py`, `api/{auth,app}.py`, `data/migrations/0009_desk_ticket.sql`, `web/front-desk.html`, `web/app.js`, ADR-17, tests
- **Agent proposed:** role from Supabase `app_metadata`, tickets written by the graph with codes only, overrides limited to cancel and same-specialty move under the existing capacity lock, an audit row per patient shown
- **Accepted:** pending human review
- **Rejected, and why:** a staff backdoor in stub mode for local demos (a passwordless staff login would be one env var away from production); free-text reasons or notes on tickets and cancellations (the audit table must not carry anything a person typed); reading the role from `user_metadata` (user-writable)
- **Agent was wrong about:** (1) the first auth edit sliced the file with indices in the wrong order and silently duplicated a block, found only when a test hit the wrong copy; (2) a header annotation defined inside a function under `from __future__ import annotations` is never resolved by FastAPI, so the idempotency header was ignored until a test sent it; (3) a regex reorder produced a syntax error and broke every test; (4) a browser test read the database before the request it was waiting for had finished
- **Evals / tests added:** 8 API tests (mutation-checked: reading the role from `user_metadata` fails 7 of 8), 3 graph tests, 6 browser tests

### Tailwind and shadcn/ui redesign
- **PR / change:** branch `ui/tailwind-redesign`: `ui/` (Tailwind v4 CLI, `src/styles.css`), compiled `web/style.css`, `web/theme.js`, four HTML heads, ADR-18, `web/tests/test_browser_theme.py`
- **Agent proposed:** keep the pages as plain HTML and JS; use Tailwind through its CLI in a separate `ui/` package and restyle the existing class names with `@apply`, so `app.js` has no diff; adopt shadcn's tokens and component recipes rather than its React components; check contrast numerically
- **Accepted:** pending human review
- **Rejected, and why:** porting to React/Vite to use real shadcn components (would rewrite the fetch and auth code the request forbids touching); a root `package.json` (Vercel would try to run a Node build for a Python deploy); Tailwind scanning `app.js` (stray utilities from ordinary words); Google Fonts (extra request on poor networks)
- **Agent was wrong about:** (1) forgot that Tailwind v4 borders default to `currentColor`, so every border rendered near-black until I looked at the screenshots; (2) banner and footer used a different width from the content column so their edges did not line up; (3) the first dark-mode toggle did nothing when storage is blocked (it re-read the empty store), found only by the new test; (4) I judged the light input border fine by eye; the computed check showed 1.4:1 against a 3:1 requirement; (5) my own earlier login code prints "null" beside Log out and no test or screenshot caught it until this review
- **Evals / tests added:** 8 browser tests (system dark mode, toggle and persistence, blocked storage, reduced motion, no sideways scroll on 4 pages at 320 px)

### Admin Login button
- **PR / change:** `web/{index,find-doctor,my-records,front-desk}.html`, `web/app.js` (nav query switches; staff form is login-only), `ui/src/styles.css`, browser tests
- **Agent proposed:** a header link that opens the existing staff sign-in, not a shortcut past it; no sign-up on the staff page
- **Accepted:** pending human review
- **Rejected, and why:** a button that goes straight to the dashboard without signing in (would expose patient names and phone numbers to anyone); a separate admin password or backdoor route (a second auth path to keep safe)
- **Agent was wrong about:** called `test_move_a_booking_to_another_time` stable after three passing runs; it was racing the alternatives request and failed on the next run, found only because this change added tests that ran it again
- **Evals / tests added:** 5 browser tests (button on each patient page, staff page links back, full path home to Admin Login to dashboard, no sign-up form on the staff page, a patient account still refused)

### Patient profile, sign-up phone, desk call numbers
- **PR / change:** `data/migrations/0010`, `api/{profile,auth,app}.py`, `services/scheduling/desk.py`, `web/{profile.html,app.js}`, ADR-19, tests
- **Agent proposed:** server-side validation and normalisation of every number; the sign-up number only seeds the row; the desk gets the phone on every card but the emergency contact on emergencies only and never address or date of birth; a nudge instead of a gate
- **Accepted:** pending human review
- **Rejected, and why:** showing address and date of birth to the desk (not needed to place a call; PRD says demographics); trusting the phone from the browser or from `user_metadata` (user-writable); requiring a complete profile before using the portal (blocks care for a data-entry reason)
- **Agent was wrong about:** the extra nav link overflowed the header at 320 px (found by the earlier no-sideways-scroll test); the saved profile loaded after sign-in and overwrote what a fast typist had entered (found by a browser test, fixed with a dirty-field check); I first expected the existing signed-in-box test to be unaffected, but the nudge changes its text
- **Evals / tests added:** 35 API tests (2 deliberately broken rules fail them), 11 browser tests

### Clickable patient cards (emergency details for the desk)
- **PR / change:** `services/scheduling/{desk,desk_api}.py`, `web/{front-desk.html,app.js,profile.html}`, `ui/src/styles.css`, ADR-19 addendum, tests
- **Agent proposed:** fetch details on demand (not in the list), only for patients in the queue, audited per open, from a query that touches the patient row only; a native dialog; the whole card and the name button both open it; plain wording for missing values
- **Accepted:** pending human review
- **Rejected, and why:** an \"Open in maps\" link (sends the address to an external service; PRD says identified data never reaches one) in favour of Copy address; putting address and date of birth in the queue list (every card load would expose them and the audit would be per list, not per look); letting staff open any patient by id
- **Agent was wrong about:** yesterday's decision, written into ADR-19, the profile page and a docstring, that the desk never sees address or date of birth; the user's emergency use case needs them, so those statements had to be found and corrected, including a privacy promise on the patient-facing page that had become untrue; also first drafted the maps link without checking it against the PRD
- **Evals / tests added:** 8 API tests (2 deliberate breaks of the queue rule and the no-reports rule are caught), 6 browser tests

### Logo in the header
- **PR / change:** `web/logo.png`, `ui/tools/make_logo.py`, the five page headers, `ui/src/styles.css`, ADR-18 addendum, tests
- **Agent proposed:** process the logo (crop, scale to header size, white to transparency) rather than drop the 1 MB file in; test on light and dark backgrounds before using it
- **Accepted:** pending human review
- **Rejected, and why:** committing the original (1 MB for a 36 px header, and a white box on the dark theme); recolouring the logo for dark mode (brand change); changing the site accent to match the logo teal without being asked
- **Agent was wrong about:** the first header put the wider brand and the nav in a 40 rem container, so on a 1100 px desktop the nav wrapped onto a second row; the screenshot showed it, no test would have
- **Evals / tests added:** 5 header-logo tests (visible, loads, alt text, links home, accessible name), a file test (RGBA and under 60 KB so the 1 MB original cannot slip back in), the 320 px no-sideways-scroll test extended to the profile page

### Hand-off cards and booking from the desk
- **PR / change:** `services/scheduling/{api,desk,desk_api}.py`, `web/{app.js,front-desk.html}`, `ui/src/styles.css`, ADR-17 addendum, tests
- **Agent proposed:** fix the missing cards first (the button promised help and queued nothing), then let staff choose a specialty, doctor and time from the card and book under the same capacity rules, with one booking per card and an audit row
- **Accepted:** pending human review
- **Rejected, and why:** storing the patient's description on the card so the specialty could be pre-chosen (cards hold codes only, so staff ask the patient); letting emergency cards be booked (they need a call and dispatch); reusing the patient booking function (it audits as a patient and has no per-ticket key); a booking panel inside the card (the queue re-renders every 10 s and would close it mid-choice, so it is a dialog)
- **Agent was wrong about:** had built the previous day's hand-off flow on the assumption that the patient's button created a card; it did not, so \"the card added to the queue\" the user described only existed on one of four paths; first draft of the new endpoint used an annotation FastAPI cannot resolve under `from __future__ import annotations` (422 on every call); two tests changed seeded slots and never restored them, which broke the next test's re-seed with a duplicate key; the first error handler in the booking dialog replaced the confirm step with the error and left staff with nothing to click
- **Evals / tests added:** 5 W1 API tests, 8 desk API tests (capacity and emergency rules mutation-checked), 7 browser tests including a full two-browser path

### Lobby photo behind the home page cards
- **PR / change:** `web/lobby*.webp`, `ui/tools/make_lobby.py`, `web/index.html`, `ui/src/styles.css`, ADR-18 addendum, tests
- **Agent proposed:** compress the 1.5 MB PNG to two WebP sizes, one photo for both themes via a CSS filter, a page-colour wash plus frosted cards so legibility does not depend on the photo, and a test that measures it
- **Accepted:** pending human review
- **Rejected, and why:** shipping the PNG (1.5 MB on a slow-network site); asking for a separate dark image (a filter was enough); judging legibility from a screenshot
- **Agent was wrong about:** (1) the first wash was so heavy the photo was barely visible, and the band ended in a hard edge; (2) the screenshot looked fine but the grey subtitle measured 3.2:1 over the photo, below the 4.5:1 the design spec requires; (3) my first contrast test was wrong twice over: it read text colours after hiding earlier text, and it parsed `oklch()` colours as digits, so its first numbers were meaningless (light passed for the wrong reason, dark failed for the wrong reason); the fixed test reads colours first and converts them with a canvas
- **Evals / tests added:** photo files small and WebP; the right photo for desktop and phone; text contrast over the photo in light and dark at 1280 and 390 px

## Patient "My appointments" page
- **Agent proposed:** a read-only `GET /appointments` scoped to the token's patient in SQL, split into upcoming and past, returning no ids; a new page linked from every patient nav and from the booking confirmation
- **Accepted:** pending human review
- **Rejected, and why:** letting the patient cancel or move from this page (the front desk owns overrides, ADR-17, and the user asked only to display them); returning the appointment id (nothing on the page needs it); new CSS (existing card classes were enough, so no Node rebuild)
- **Agent was wrong about:** (1) built the new page by slicing the profile page's HTML with offsets taken before a title replacement, which cut the notice and lead text mid-word; found by reading the output, fixed by hand; (2) added the router import out of order, which ruff caught
- **Evals / tests added:** API: sign-in required, staff refused, a new patient sees none, own booking with only five fields, another patient's booking never shown (fails with the patient filter removed), cancelled and passed bookings under past; browser: own vs another patient, cancelled moves to past, nav link on every patient page

## Consultation scribe: design, ADR-20 and the 40-case set
- **Agent proposed:** dictation by the doctor, a model that structures but never prescribes, a code-level grounding check for medicines, stock flags with a stale state, a pause for the doctor, and a pharmacy that gets prescription lines only; the answer key and the ADR written before any code
- **Accepted:** the four decisions were chosen by the owner; the rest is pending human review
- **Rejected, and why:** sending the whole SOAP note to the pharmacy (breaks the access matrix); letting the system suggest a substitute when stock is out (S10); diarising a whole consultation (not needed for dictation)
- **Agent was wrong about:** in the first draft of the set one case expected the medicine "BP tablet" while the transcript said "blood pressure tablet"; the structural test that checks the answer key against its own transcript caught it
- **Evals / tests added:** `evals/sets/w3.jsonl` (40 cases) and 7 structural tests; the cases themselves cannot be run until the scribe exists

## NLEM 2022 medicine list from an Indian government source
- **Agent proposed:** take India's National List of Essential Medicines (a government notification) as the formulary candidate, keep the raw PDF out of git, commit only a derived CSV with a transform, tests and an inventory note on source, date, hash and licence
- **Accepted:** pending human review
- **Rejected, and why:** the ABDM ICD-10 value set (only 7 sample codes); SNOMED CT and the Indian Pharmacopoeia (need licences, not ours to download); third-party Jan Aushadhi price lists (no official file reached)
- **Agent was wrong about:** (1) the first parser found 341 rows and then 364 because it assumed numbers like 1.2.1 and missed four-level ones like 18.3.1.6, so metformin and azithromycin were missing, which a spot-check of common drugs caught; (2) while writing the inventory I typed a placeholder in the place of the file's SHA-256 and had to replace it with the real hash
- **Evals / tests added:** `data/transforms/tests/test_nlem.py` (parser on a sample incl. glued sub-headings and four-level numbers; committed CSV has unique numbers, at least 370 names, key molecules, valid levels, no page-header junk)

## Scribe build: grounding, review, signing, pharmacy and patient views, doctor and pharmacy logins
- **Agent proposed:** drafts as `draft` rows (the pause), a code-level grounding check on every model output, signing blocked while any line says "[doctor to specify]", prescription lines written only at signing, a pharmacy that sees lines and never the note, a pharmacist-only append-only table for substitutions, roles from `app_metadata` (doctor also linked by `doctor_id`), and an offline stand-in drafter so the flow runs without a model
- **Accepted:** pending human review
- **Rejected, and why:** a LangGraph interrupt for the pause (a draft row survives restarts and doubles as the unfinished-drafts list); a new `doctor.auth_user_id` column (the admin-set `doctor_id` in `app_metadata` needs no schema change); letting the system suggest a substitute when stock is out (S10); re-checking a doctor's own edits against the transcript (the doctor is the authority, grounding is for the model)
- **Agent was wrong about:** (1) grounding looked a brand up by the whole phrase "Crocin 650", so the molecule was never found; the W3 case run caught it and the lookup is now per word; (2) four W3 answer keys were wrong: three expected a class-only line to drop the duration the doctor had dictated, and one expected "nirmatrelvir with ritonavir" to be one line; I corrected them and recorded the change in the set README; (3) my first runner flagged a correct brand mapping as an invented molecule (its own check used the old whole-phrase lookup); (4) the offline drafter listed "caffeine" as a medicine from "reduce caffeine", so it now skips advice to avoid something; (5) I added the scribe lane without updating two existing tests that count mounted lanes
- **Evals / tests added:** 14 API tests (roles never mix, draft invisible to patient and pharmacy, sign then pharmacy and patient views, signed note immutable and sign retry harmless, other doctor 404, idempotency keys, a lying model cannot add a medicine or a dose, signing blocked until named, reject redraft, stock flags incl. stale, pharmacist-only substitution and append-only table, amend supersedes old lines, patient sees only their own); 4 browser tests (full doctor to pharmacy to patient flow in three separate sessions, class must be named before signing, each staff account only its own page, login links); the 40 W3 cases run through the real service. Mutation checks: with grounding removed and with the sign gate removed, the matching tests fail

## Pharmacy review before signing, and speech-to-text
- **Agent proposed:** an explicit **Send to pharmacy** step (lines only, never the note, never an automatic copy of an unreviewed draft); pharmacy confirms or declines each line with a required reason; the doctor can sign only when every *current* line has a matching confirmed line, so editing a sent line makes it a new line that must be sent again; a confirmed line is dispensable only after signing; Whisper on the existing Cloudflare account in 30 s browser pieces, with the audio never stored and the text put in the transcript box for the doctor to correct before drafting
- **Accepted:** pending human review (the owner chose the send step and Cloudflare Whisper from two options each)
- **Rejected, and why:** sending lines to the pharmacy automatically when the model drafts them (unreviewed model output would reach a second person); browser built-in dictation (audio goes to a browser vendor, weak on mixed Hindi-English); letting the pharmacy substitute before signing (S10: only a person decides, and now the doctor decides the change and re-sends)
- **Agent was wrong about:** (1) I wrote a test expecting a declined line to stay `declined` after the doctor changed it and re-sent; the code withdraws it and the decline lives in the append-only `rx_fulfilment`, so the test was wrong, not the code; (2) one structural test indexed `input["decision"]` on cases that have none and failed on the first run
- **Evals / tests added:** W3 cases 41-46 (send shows lines only; decline blocks signing and shows the reason; decline, fix and re-send signs and keeps the decline on record; sign without sending is blocked; editing a confirmed line is blocked; dispensing before signing is blocked) and a structural test; 11 API tests (lines private until sent, signing gate, decline and fix, edited line must be re-sent, no dispensing before signing, withdrawn line cannot be confirmed, only a pharmacist can answer, speech route: text out and audio not stored, empty/oversized/other roles refused, failure leaks nothing); 4 browser tests (full send, confirm, sign, dispense flow with the doctor's page updating itself, decline path, class-of-medicine cannot be sent, dictation with a stubbed microphone). Guard checks: turning off the signing gate fails cases 42, 44, 45 and 3 API tests; turning off the dispense-before-sign check fails case 46 and 1 API test

## Observability with Langfuse (metadata only)
- **Agent proposed:** one trace per request keyed by `X-Trace-Id` (Langfuse's id derived from it), generations for every call through the single LLM adapter, spans for embeddings and speech-to-text, and events for the guards (red-flag rule ids, grounding counts, sign blocked, pharmacy answers) as counts and codes; a single `clean()` through which all metadata passes so free text cannot reach Langfuse; off unless both keys are set; failures swallowed; a flush before the response returns because Vercel can freeze the instance
- **Accepted:** pending human review (the owner chose Langfuse Cloud and metadata only)
- **Rejected, and why:** sending prompts and outputs even on synthetic data (breaks the no-identified-data rule the moment real data arrives; a later opt-in switch is listed as not built); self-hosting Langfuse (the live site could not reach it); relying on the library's automatic parent tracking (see below)
- **Agent was wrong about:** (1) I assumed OpenTelemetry's current span would parent my events; Starlette 1.x opens its own span per request and Langfuse does not export it, so events pointed at a parent that did not exist. A test caught it (a guard event whose parent was not the request span); I now pass the parent explicitly; (2) I first put the request span in `BaseHTTPMiddleware` and assumed the cause was the middleware type; a minimal app showed it was not, and a plain ASGI middleware stayed because it keeps the endpoint in the same task; (3) a test client (also OpenTelemetry-aware) leaked its own client span into the app and made a request look like a child, which is why a request root is now forced
- **Evals / tests added:** 11 tracing tests (off without keys and with `TRACING=off`; `clean()` keeps tokens and withholds sentences; a model call exports no prompt and no answer, plus a mutation check that fails when `clean()` is removed; generation carries model, outcome, tokens, cost and a trace id derived from `X-Trace-Id`; a failed call is a fallback with the failure class; tracing failures never change a result; nesting across a thread and a foreign span) and 3 scribe tests (guard events are counts and codes inside the request's trace; a class-only line is counted not named; speech route traces sizes only)
