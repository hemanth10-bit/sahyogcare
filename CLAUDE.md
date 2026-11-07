# Sahyog Care Companion

Core tier: **W1 Find my doctor** (triage, red flags, specialty, shortlist, booking) and **W2 My records** (PDF ingest, patient-scoped cited answers). Client, people and figures are fictional; all data is public or synthetic. Not clinically validated.

## Start of every session

Read `docs/MEMORY.md` (state and decisions), `docs/RULES.md` (binding), and the part of `docs/ARCHITECTURE.md` and `docs/TASKS.md` that covers your task. Do not re-derive decisions already logged in `docs/DECISIONS.md` or `docs/adr/`.

## Commands

- Install: `uv sync` (Python 3.12 only; versions are pinned, see `docs/adr/ADR-14-dependency-pins.md`). Add `--extra ocr` for Tesseract OCR; the `phi` extra holds a planned, unused package; tracing (Langfuse, ADR-21) is in the default install and off until `LANGFUSE_*` keys are set
- Database: `cp .env.example .env`, then `docker compose -f infra/docker-compose.yml up -d`
- Migrate: `uv run python data/migrate.py`
- Test: `uv run pytest` (schema tests need the local database running)
- Lint/format: `uv run ruff check .` and `uv run ruff format .`
- Styles: edit `ui/src/styles.css`, then `cd ui && npm ci && npm run build` (Tailwind v4 + shadcn tokens, ADR-18). The compiled `web/style.css` is committed; never edit it by hand. `npm run check` fails if it is stale. Node is only needed to change styles.

Do not bump a pinned dependency to fix a problem. `openai` is held at 1.x because `ragas` needs it; resolve conflicts with `uv lock`, not by guessing versions.

## Layout

- `services/scheduling` W1, `services/records` W2, `services/agent` shared graph code, `services/scribe` (not in Core)
- `data/` migrations (`data/migrations`, append-only), transforms and their tests, synthetic generators
- `evals/` golden sets (`evals/sets/*.jsonl`), structural tests, run outputs
- `infra/` compose and deploy notes, `memo/` executive memo, `docs/` specs and plan, `ui/` stylesheet source (builds `web/style.css`)

## Hard rules (full list in `docs/RULES.md`)

- Red-flag rules run before any model or booking step. Red-flag recall on the eval set must stay 100%.
- Patient scope is applied in SQL at retrieval, from the auth context, never from a prompt or model output. Scope leaks must be 0.
- No diagnosis and no dose in patient-facing text.
- Nothing clinical persists as final before a doctor signs; drafts stay `draft`. Signed notes are immutable.
- All model calls go through the single LLM adapter with a schema, timeout, fallback and trace id. No provider SDK imports elsewhere. Use the fake client in tests and local work.
- Every write endpoint takes a client-generated idempotency key.
- Never read, write or paste real patient data, keys, tokens or the contents of `.env`. Synthetic data only. Do not log identified data.
- Changing any of S1 to S10 needs an ADR and a test that fails before the change and passes after.

## How to work

- Spec and eval cases first, then code. A guardrail is not done until a red-team case fails when the guardrail is removed.
- Plan before non-trivial changes and keep diffs small. Do not expand scope beyond the personas in `docs/PRD.md` section 4.
- Match the surrounding code: naming, comment density, idiom. Comment the why. Typed Python; shared `pydantic` models.
- Migrations are new numbered files. Never edit an applied migration.
- Agent-written clinical content (red-flag lists, specialty labels, Hindi-English wording) is a draft. Say it is unreviewed in the PR.
- When two source docs conflict, do not pick silently. Add the conflict to `docs/MEMORY.md` under Source conflicts.
- Verify library and API claims against the docs for the pinned version before relying on them.

## Done means

Tests pass, eval cases added or updated, `docs/TASKS.md` and `docs/MEMORY.md` updated in the same change, and one entry added to `AI-COLLABORATION.md` (what you proposed, what was rejected and why, one concrete thing you got wrong). That log is a pass/fail gate: keep the entry honest and specific.

## Team lanes

Several people work in parallel, each with their own agent session. Edit only the folders for your lane; if you need a change elsewhere, ask the owner.

| Lane | Edits |
|---|---|
| 1 Platform and integration | API app, `infra/`, compose file, merging |
| 2 Data | `data/` (not applied migrations) |
| 3 W1 | `services/scheduling/` |
| 4 W2 | `services/records/` |
| 5 Evals, web pages, write-up | `evals/`, web pages, `memo/` |

Your lane is stated in the first message of the session. If it is not, ask before editing anything.
