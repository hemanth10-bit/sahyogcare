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
