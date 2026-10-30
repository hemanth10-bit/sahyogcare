# RULES — Working agreements for humans and coding agents

Binding on every contributor and every coding agent in this repo. Rules 1–10 are the delivery office's house rules (deck p.38); the rest apply them to this codebase.

## A. House rules

1. Write the spec and the eval set before the first prompt. A prompt without a test is a guess.
2. Prompts, schemas and eval sets live in the repo and change only through pull requests.
3. **Every PR carries an AI-collaboration note**: what the agent proposed, what was rejected, why. This is the pass/fail gate: a repo without these notes is not scored. Log in `AI-COLLABORATION.md`, one entry per PR.
4. A coding agent never sees real identified data; it works on the generated/synthetic layer only.
5. Deterministic first: when the rule is known, write code and keep the model for the fuzzy step.
6. Every model call has a **schema, timeout, fallback and trace id**, or it does not ship.
7. Read the trace before changing the prompt. Most "prompt problems" are retrieval or state problems.
8. Any clinical or financial effect waits for a named human. The graph pauses, it never guesses.
9. Keep an ADR log; the steering review walks through it, not through the code.
10. When the model surprises the team, the case goes into the eval set the same day.

## B. Safety invariants (never relax, never "temporarily" bypass)

| # | Invariant | Enforced by |
|---|---|---|
| S1 | Red-flag rules run **before** any model or booking step; recall on eval set stays 100% | Rules engine node + eval gate |
| S2 | No diagnosis and no dose in any patient-facing text | Output guardrail + red-team cases |
| S3 | Patient scope is applied **in SQL at retrieval**, from the auth context, never from prompt or model output | Retriever signature takes `AuthContext`, not a raw id |
| S4 | Every cited `doc_id` must be in the caller's retrieved set; otherwise block and open an incident | Deterministic post-check |
| S5 | A clinical note is `draft` until a doctor signs; drafts are invisible to patient services and the HIS adapter | Schema status + interrupt |
| S6 | Signed notes are immutable; an edit creates a new version with a hash in the audit event | DB rule/trigger + test |
| S7 | No medicine appears in P unless grounded in the transcript; otherwise `[doctor to specify]` | Grounding check |
| S8 | Nothing identified crosses the boundary; all external model calls go through the egress adapter | Single LLM adapter, no direct SDK imports elsewhere |
| S9 | Audio is deleted ≤ 24 h and deletion writes an audit event | Lifecycle rule + scheduled job |
| S10 | Pharmacists decide substitutions; the system only flags | No write path for substitutions |

A change that touches S1–S10 needs an ADR and a failing-then-passing test.

## C. Coding conventions

- Python, typed. `pydantic` models are shared between the API, data layer and LLM output schemas (one definition).
- Match surrounding code: naming, comment density, idiom. Comment the *why*, not the what.
- One FastAPI router per workflow (W1/W2/W3) so they can scale apart.
- Every write endpoint takes a client-generated **idempotency key**.
- Compile graphs once at start-up. Node-level timeouts and retries (capped exponential backoff, circuit breaker).
- Model calls only through the vendor-neutral wrapper. No provider names in graph or business logic.
- Tools via MCP interface; adapters (CSV/REST stock) are interchangeable without touching a graph.
- Log with trace id; never log identified data or prompts containing it.
- Schemas stay language-agnostic: no English-only enums, no assumptions in keys.
- No secrets, tokens or real data in the repo, ever. Config via environment.
- Prices are never hard-coded; cost sheets record the price-list date.

## D. Testing and evals

- Golden sets per workflow, written **before** the graph: W1 30 (Core)/80 (Pro), W2 30/80, W3 40 (Pro), Platform load profile.
- Each case stores `id, input, expect, must_not, source, added_by, version`.
- Layers of judgment, cheapest first: deterministic checks → reference-based → calibrated model judge (ragas; calibrate on 20 human-graded samples; never the only gate) → doctor spot-check (10%) → red-team set.
- **Zero tolerance:** one scope leak or one invented molecule fails the release. A missed red flag stops the release.
- Every guardrail has a red-team case that fails when the guardrail is removed.
- Each data transformation has a test under `data/transforms/tests`.
- A target that is missed is reported with the measured number and reason. Never silently dropped.

## E. Dependencies and research

- Research a library in ≤ 30 min: docs for the current major → changelog/migration → top open issues → minimal repro → ADR with version pinned and check date.
- Pin versions; write the check date beside the pin. Treat tutorials older than the pinned version as unverified.

## F. Process

- Spec → eval set → scaffold (plan first, then diffs a human actually reads) → review against the PHI checklist → evaluate → ship and observe.
- PR checklist: spec/eval linked · AI-collaboration note · PHI checklist done · no secrets/real data · traces on new model calls · ADR if S1–S10 or an interface changed.
- Late change requests: restate in one sentence → impact list → three options (absorb / trade / defer) → ADR → tell the client the same day → add eval cases before code.
- Templates (task card, ADR, data contract) are plain text in the repo; an empty field means "incomplete", never blank.

## G. Agent-specific

- Plan first for anything non-trivial; show diffs, keep them small.
- Don't expand scope. Anything serving no persona in PRD §4 is out.
- If a source doc conflicts with another, don't pick silently. Add to [MEMORY.md](MEMORY.md) → Source conflicts.
- Update TASKS.md and MEMORY.md in the same change as the work they describe.
