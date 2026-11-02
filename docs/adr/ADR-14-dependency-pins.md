# ADR-14 Dependency pins (Core)

Status: accepted (draft by agent; pending human review) · Checked: 2026-10-30 against PyPI · Interpreter: CPython 3.12 via uv (ADR-11)

## Decision
Pin exact versions in `pyproject.toml`; `uv.lock` is committed. `uv lock` and `uv sync` succeed on 3.12 and the core imports load.

## Differences from the deck's list (ARCHITECTURE §4, "checked 21 Oct")
| Package | Deck | Pinned | Why |
|---|---|---|---|
| langgraph | 1.2.16 | 1.2.18 | Newer patch on PyPI |
| langfuse | 5.0.3 | 5.0.4 | Newer patch |
| presidio-analyzer | 2.2.364 | 2.2.366 | Newer patch; needs Python < 3.15 |
| openai (adapter for OpenRouter) | – | **1.109.1**, not 3.41.0 | `ragas` 0.4.3 depends on `instructor`, which needs `openai<2`; the resolver fails with 3.x |
| others | as deck | as deck | langgraph-checkpoint-postgres 3.2.0, mcp 2.3.0, ragas 0.4.3 unchanged |

## Cost accepted
- openai SDK is two majors behind. We only use chat completions against OpenRouter's compatible endpoint, which 1.x supports. **Switch trigger:** ragas ships a release that allows openai ≥ 2, or evals move to a separate environment.
- ragas 0.4.3 was released 2026-01-13 and is the oldest of the key pins.
- `faster-whisper`, `redis`, `gunicorn` left out until Pro or deploy needs them.

## Not yet done (RULES §E asks for more than a version check)
- Changelog and top-open-issues review per package.
- Presidio needs a spaCy model downloaded; Tesseract is a system binary, not a pip package. Both must go into the Docker image.

## Interrupt/resume repro (done 2026-10-30)
`services/agent/tests/test_interrupt_resume.py`, against local `pgvector/pgvector:pg16` (pgvector 0.8.7):
- A graph pauses at `interrupt()` and surfaces the options payload.
- A **new connection and a newly compiled graph** (stands in for another replica) sees `next == ("ask_patient",)` and completes with `Command(resume=...)`; the booking node runs only after the resume.
- 2 tests pass with langgraph 1.2.18 + langgraph-checkpoint-postgres 3.2.0. Not yet tested: Supabase's pooler (transaction mode can break prepared statements; check at the hosting smoke test), concurrent resumes of one thread.

## Addendum 2026-11-02: playwright==1.64.1 (dev only)
Browser tests for the two pages (`web/tests/test_browser_pages.py`). Dev group only, so it is not in `api/requirements.txt` (exported with `--no-dev`) or the Vercel bundle. Needs a one-time `uv run playwright install chromium` (about 100 MB, outside the repo); the tests skip with that instruction if the browser or Postgres is missing. Pulls greenlet and pyee.
