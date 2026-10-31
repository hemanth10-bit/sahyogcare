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

### W2 ingest and ask (Lane 4)
- **PR / change:** `services/records/` (ingest, ask graph, retrieval, safety rules, audit, consent check, router, eval hook, 35 tests)
- **Agent proposed:** PDF ingest with OCR that degrades to a `needs_ocr` status when Tesseract is absent (serverless host has none); a LangGraph ask graph (guard, SQL-scoped retrieval, grade with one widen, cited answer, safety check); a deterministic post-check that every cited chunk id was retrieved for the caller; one audit row per document read; instruction-like lines in PDFs neutralised before indexing
- **Accepted:** all of it (pending human review). Wording rules for dose, diagnosis and "other person" are agent-written, regex-based and not clinically reviewed
- **Rejected, and why:** a process-wide or on-disk embedding cache (a table keyed by content hash would be a cross-patient store, so the cache is in-memory only); Presidio for PHI tagging (needs a spaCy model download that a serverless host cannot do; a regex tagger sets `phi_status` instead); name-matching against the patient table to detect "another person" (that reads other patients' names, which defeats the point; retrieval scope already prevents a leak)
- **Agent was wrong about:** (1) kept `from __future__ import annotations` in the FastAPI router while using `Annotated[..., Depends(auth)]` with a closure-local `auth`; FastAPI could not resolve the string annotation, so every route returned 422 until the import was dropped. (2) Started the throwaway Postgres on port 55432, which another lane already held, and the Docker CLI error gave no clue; moved to 56433
- **Evals / tests added:** scope-leak tests with a negative control (both layers removed makes them fail, confirmed by temporary removal); red-team PDF; citation integrity; foreign-document refusal and audit; per-read audit rows; consent expiry; needs_ocr; idempotent upload; `evalhook.run_w2_case` test
