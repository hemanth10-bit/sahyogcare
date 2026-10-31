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

### Lane 5: W2 eval set, runner, web pages, memo
- **PR / change:** `evals/sets/w2.jsonl`, `evals/run.py`, `evals/mock_server.py`, `web/`, `memo/`
- **Agent proposed:** one runner with HTTP, in-process and dry-run backends; a mock API that answers from each case's own `expect`; negative-control flags that inject a scope leak or a missed red flag; static pages with a `?mock=1` mode; a memo whose every figure is `TODO-MEASURE`
- **Accepted:** pending human review
- **Rejected, and why:** inventing plausible metric values for the memo (would be fabricated); a model-judged faithfulness score in the runner (no calibrated judge yet, so it prints "not measured"); mapping placeholder ids to the Lane 2 manifest (the manifest does not exist yet)
- **Agent was wrong about:** the first dry run failed w1-015 because the mock sent a "front desk" message for every non-booking outcome, so the single-turn clarify case scored as front_desk. The mock, not the runner, was at fault. Also a dry run cannot show quality: it echoes the expected answers, so 100% there means only that the plumbing and gates work
- **Evals / tests added:** 4 structural tests for w2, 4 runner tests (dry run passes, scope-leak control fails, missed-red-flag control fails, wording regexes). Web pages were smoke-tested in jsdom under `?mock=1` (emergency, booking, cited answer, refusal), not in a real browser
