# Sahyog Care Companion

**An agentic patient-and-clinic platform for a (fictional) two-city hospital network: find the right doctor and book without a phone call, ask questions of your own medical reports with a source on every answer, and let doctors dictate a consultation that becomes a signed note, a pharmacy-checked prescription and a patient-readable record.**

Built as a forward-deployed-engineer (FDE) engagement: a messy client brief, hard safety constraints, two weeks of runway, and a requirement to leave behind something a steering committee can interrogate rather than just admire.

> **Read this first.** The client, the people and every figure are fictional; all data is public or synthetic. This is **not clinically validated**: the red-flag rules, specialty labels, Hindi-English wording and the scribe's evaluation cases were drafted by an AI agent and need a clinician (and for the scribe, a pharmacist) before any real use. The free cloud tiers used for the demo are not shown to be India-resident, so the data-residency mandate is **not** claimed. The live demo is private (behind Vercel authentication).

---

## Contents

1. [The engagement: an FDE narrative](#1-the-engagement-an-fde-narrative)
2. [What was built](#2-what-was-built)
3. [Architecture](#3-architecture)
4. [Tech stack and why](#4-tech-stack-and-why)
5. [Safety invariants](#5-safety-invariants-s1s10)
6. [How we know it works](#6-how-we-know-it-works)
7. [Decisions and trade-offs](#7-decisions-and-trade-offs)
8. [AI and platform glossary](#8-ai-and-platform-glossary)
9. [Run it](#9-run-it)
10. [Repository map](#10-repository-map)
11. [Known limits and what comes next](#11-known-limits-and-what-comes-next)

---

## 1. The engagement: an FDE narrative

### The client and what they said
Sahyog Health Network runs 3 hospitals and 11 clinics in Pune and the same again in Hyderabad. Their own numbers: 3.1 million outpatient visits a year, 41% of bookings made by phone, 18% no-shows, 2.4 million scanned report PDFs a year that nobody can query, and 11 minutes of every consultation spent typing. The board's ask, in one line: *an AI that books appointments, answers questions about reports, and writes clinical notes.*

### What the client actually needed
The first job of a forward-deployed engineer is to translate **what they want** into **what they need**, because the gap is where the design decisions are:

| The client wants | The client actually needs | So the design does |
|---|---|---|
| "An AI that books appointments" | Fewer phone calls **without** a bot that books the wrong slot or misses an emergency | Red-flag **rules run before any model**; booking is idempotent; the front desk can override and sees a live queue |
| "Ask questions about my reports" | Nobody else ever reads those reports | The patient filter lives **in SQL at retrieval**, taken from the verified login, never from a prompt; zero-tolerance leak tests |
| "AI-written clinical notes" | Doctors not blamed for a line the model invented | A draft is a database state, not a suggestion; **nothing is final until a doctor signs**; any medicine the doctor did not say becomes `[doctor to specify]` |
| "Use a good LLM" | Identified data stays controlled; the vendor stays swappable | One LLM adapter with a schema, timeout, fallback and trace id; nothing else may import a model SDK |

### How the work was run
- **Spec and evals first.** Every workflow had a golden evaluation set written *before* the code (30 cases for find-a-doctor, 16 for records, 46 for the scribe), and each guardrail has a red-team case that must fail when the guardrail is removed. A guardrail without a failing test is a sentence, not a control.
- **Deterministic first.** Where the rule is known (is this chest pain a red flag? does this patient own this document? is this slot still free?) it is plain code or SQL. The model is used only for the fuzzy step (symptoms to specialty, dictation to a structured draft).
- **Decisions on paper.** Twenty-one architecture decision records (ADRs) so a reviewer can pick any decision and ask "why, and what would change your mind?"
- **Built with an AI pair, and logged honestly.** The whole build was done with AI coding agents. [`AI-COLLABORATION.md`](AI-COLLABORATION.md) records, per change, what the agent proposed, what was rejected and why, and one concrete thing the agent got wrong. That log is a pass/fail gate for the engagement, so it is specific: wrong answer keys, a brand-name lookup that never matched, a signing gate test that expected the wrong status.
- **Scope grew at the owner's request, and each growth came with its own ADR and tests**: patient appointments, the doctor scribe, pharmacy confirmation before signing, speech-to-text, and observability.

### The client's fears, and the first proof owed to each
| Stakeholder | Fear | What we show |
|---|---|---|
| Chief medical officer | AI advice harms a patient | The red-flag gate, tested on hard cases (recall must stay 100%) |
| CIO | Lock-in, data leak | One adapter for models; the egress boundary drawn in the architecture |
| Compliance officer | A privacy-law breach in month one | Audit rows with trace ids, consent table, scope-leak tests |
| Doctors | Being blamed for an AI note | Proof nothing persists unsigned; signed notes cannot be altered, only versioned |
| Front desk | Being replaced | Escalation queue, patient details on demand (logged), booking on a patient's behalf |
| Pharmacy | Software-made substitutions | Stock flags only; a person decides every change |
| Patients | Strangers reading their reports | Scope guard in SQL and a citation on every answer |

### What an FDE leaves behind
Not a demo, but a **system with its reasoning attached**: ADRs, an eval harness, a safety-invariants table that cannot be relaxed without a new ADR and a failing-then-passing test, a deploy runbook, and an honest list of what is unproven (section 11).

---

## 2. What was built

| Surface | Who | What it does |
|---|---|---|
| **Find my doctor** (W1) | Patient | Symptoms in; emergency rules first (fixed wording and a 112 prompt, never slots); otherwise at most one clarifying question; three doctors with free times; booking that cannot double-submit |
| **My records** (W2) | Patient | Upload a report PDF; ask questions; answers come only from that patient's own documents, each with citations; refusals for other people's data, for things not in the record, and for diagnosis or dose requests |
| **My appointments** | Patient | Upcoming and past appointments, including ones the front desk booked on the patient's behalf; and the doctor's signed visit notes, word for word, with the state of each prescription |
| **Profile** | Patient | Contact details, emergency contact, date of birth |
| **Front desk** | Staff | Queue of emergencies and "could not choose a doctor" escalations; book, move or cancel on a patient's behalf; patient details opened on demand and logged |
| **Doctor scribe** (W3) | Doctor | Dictate (speech-to-text) or paste; a structured SOAP draft made from the doctor's words only; review, edit, reject-and-redraft, send medicines to the pharmacy, sign |
| **Pharmacy desk** | Pharmacist | Sees prescription lines only, never the clinical note; confirms or declines each line with a reason before signing; dispenses only after signing; records any substitution as their own decision |
| **Platform** | Everyone | Roles from Supabase Auth, audit events, idempotency keys on every write, a single LLM adapter, a deploy to Vercel and Supabase |

The scribe flow end to end:

```mermaid
stateDiagram-v2
    [*] --> Dictated: doctor dictates or pastes a transcript
    Dictated --> Draft: model structures S, O, A, P and medicine lines
    Draft --> Draft: code grounds every line in the doctor's words
    Draft --> Draft: doctor edits or rejects with a comment (redraft)
    Draft --> WithPharmacy: doctor clicks Send to pharmacy (lines only)
    WithPharmacy --> Draft: pharmacy declines a line (reason shown to the doctor)
    WithPharmacy --> Confirmed: pharmacy confirms every current line
    Confirmed --> Draft: doctor edits a line (it must be sent again)
    Confirmed --> Signed: doctor signs (note hash written to the audit log)
    Signed --> Dispensed: pharmacy dispenses (only after signing)
    Signed --> Draft: amend creates version n+1, the old version is untouched
    Dispensed --> [*]
```

---

## 3. Architecture

### 3.1 System view

```mermaid
flowchart LR
  subgraph Clients["Browsers (static pages, vanilla JS, Tailwind v4 tokens)"]
    P["Patient: find doctor, records,<br/>appointments, profile"]
    D["Doctor: scribe"]
    PH["Pharmacy desk"]
    FD["Front desk"]
  end

  subgraph Vercel["Vercel"]
    STATIC["Static web/ (CDN)"]
    FN["FastAPI function<br/>routers: /w1 /w2 /desk /scribe /pharmacy /visits<br/>middleware: trace id, idempotency, auth roles"]
  end

  subgraph Core["Application services (Python 3.12)"]
    W1["W1 scheduling<br/>LangGraph graph<br/>red-flag rules, specialty match,<br/>shortlist, interrupt, book"]
    W2["W2 records<br/>ingest and ask<br/>chunk, embed, retrieve in SQL,<br/>cite, safety check"]
    W3["W3 scribe<br/>draft rows, grounding,<br/>stock flags, review, sign"]
    LLM["Single LLM adapter<br/>schema, timeout, fallback,<br/>daily cost cap, trace id"]
  end

  subgraph Supabase["Supabase (Mumbai)"]
    AUTH["Auth<br/>roles in app_metadata"]
    PG[("Postgres 17 + pgvector<br/>RLS, append-only audit,<br/>signed-note trigger")]
  end

  subgraph External["Outside the boundary (synthetic data only today)"]
    OR["OpenRouter<br/>small chat model"]
    CF["Cloudflare Workers AI<br/>bge-m3 embeddings<br/>Whisper speech-to-text"]
    LF["Langfuse<br/>traces, metadata only"]
    SMS["SMS gateway (mock)"]
  end

  P & D & PH & FD --> STATIC
  P & D & PH & FD -- "HTTPS + bearer token" --> FN
  FN --> AUTH
  FN --> W1 & W2 & W3
  W1 & W2 & W3 --> LLM
  W1 & W2 & W3 --> PG
  LLM --> OR
  W2 --> CF
  W3 --> CF
  FN -. "traces (ADR-21)" .-> LF
  W1 & W3 --> SMS
```

### 3.2 Find my doctor (W1): rules before the model

```mermaid
flowchart TD
  A["Patient describes symptoms"] --> B{"Red-flag rules<br/>(plain code, S1)"}
  B -- "emergency" --> C["Fixed emergency wording + 112<br/>Desk ticket created. No booking UI."]
  B -- "clear" --> D["Model maps symptoms to a specialty<br/>(validated crosswalk, schema-bound)"]
  D --> E{"Confident enough?"}
  E -- "no, first time" --> F["One clarifying question"]
  F --> D
  E -- "no, twice" --> G["Hand off to the front desk"]
  E -- "yes" --> H["Three doctors with free slots (SQL)"]
  H --> I["interrupt(): patient picks a slot"]
  I --> J["Book in one transaction<br/>(idempotency key, capacity check)"]
  J --> K["Confirmation message"]
```

### 3.3 My records (W2): the scope lives in SQL

```mermaid
flowchart LR
  U["PDF upload"] --> X["Parse (OCR fallback locally)"] --> Y["Chunk by section"] --> Z["Embed, cached by content hash"] --> V[("doc_chunk<br/>vector(1024)<br/>HNSW, RLS")]
  Q["Question + verified login"] --> S["Scope guard"] --> R["Retrieve: patient filter in SQL<br/>(never from the prompt)"] --> V
  R --> G["Grade context"] --> M["Answer with citations"] --> T{"Every cited document in the<br/>retrieved set? No diagnosis, no dose?"}
  T -- "no" --> BLK["Block and flag"]
  T -- "yes" --> OUT["Answer shown"]
```

### 3.4 Where identified data goes

| Class | Examples | Crosses the boundary today? |
|---|---|---|
| Identified | Names, phone, report text, transcripts | The demo data is synthetic, so it does; **real data would need a scrubber and in-region hosting first** (S8 is not satisfied for real data) |
| Metadata | Trace ids, model names, token counts, rule ids | Yes, to Langfuse, by design ([ADR-21](docs/adr/ADR-21-observability-langfuse.md): no prompts, no transcripts, no names) |
| Audio | Dictation chunks | Sent to Cloudflare for transcription, **never stored by us** |

---

## 4. Tech stack and why

| Concern | Choice | Why (and the ADR or doc that argues it) |
|---|---|---|
| Language and packaging | Python 3.12, `uv`, exact version pins | Reproducible installs; one definition of every shared `pydantic` model across API, data and model output ([ADR-14](docs/adr/ADR-14-dependency-pins.md)) |
| API | FastAPI | Typed, one router per workflow so they can scale apart; stateless because run state lives in the database |
| Orchestration | LangGraph 1.x, Postgres checkpointer | Pause-and-resume (`interrupt`) for "the patient picks a slot"; any replica can resume any run |
| Database | Postgres + **pgvector** (HNSW, cosine), on Supabase (Mumbai) and in Docker locally | Relational data and vectors in one place, so the patient filter is a `WHERE` clause, not a hope ([ADR-07](docs/DECISIONS.md)) |
| Isolation | Row-level security, triggers | Signed notes are immutable and audit rows append-only **inside the database** |
| Auth | Supabase Auth; roles in `app_metadata` (never `user_metadata`) | Roles are set by an admin; users cannot grant themselves anything ([ADR-16](docs/adr/ADR-16-supabase-auth.md), [ADR-17](docs/adr/ADR-17-front-desk.md)) |
| Chat model | OpenRouter behind one adapter | Swap the model without touching business logic; per-day spend cap; fake client for tests ([ADR-02](docs/DECISIONS.md)) |
| Embeddings | Cloudflare Workers AI `bge-m3` (1,024 dims) | Multilingual (Hindi and English); hosted, so it fits free-tier hosting ([ADR-03](docs/DECISIONS.md)) |
| Speech to text | Cloudflare Workers AI Whisper (large-v3-turbo), 30-second browser chunks | One account already in use; audio held in memory only ([ADR-20 addendum 2](docs/adr/ADR-20-scribe-soap-pharmacy.md)) |
| Hosting | Vercel (static pages + one Python function) and Supabase | Free tiers for the demo ([ADR-15](docs/adr/ADR-15-vercel-supabase.md)); the function installs only its default dependencies at cold start |
| Front end | Static HTML, vanilla JS, Tailwind v4 with shadcn design tokens, no React | Tiny and fast, accessible by default, no build step to run the pages ([ADR-18](docs/adr/ADR-18-tailwind-shadcn-tokens.md)) |
| Evaluation | Golden sets in JSONL, a runner with hard gates, `ragas` for judged faithfulness | Zero tolerance gates: one scope leak, one invented medicine, or a missed red flag fails the release |
| Tests | `pytest`, Playwright real-browser tests, `ruff` | 480+ tests including browser flows for every role |
| Observability | Langfuse on OpenTelemetry, metadata only | Per-request traces keyed by the same id users see; built and tested; off until `LANGFUSE_*` keys are set ([ADR-21](docs/adr/ADR-21-observability-langfuse.md)) |
| Medicine reference | India's National List of Essential Medicines 2022 (CSV + transform + tests) | A public formulary for stock flags and brand-to-molecule mapping; source and licence recorded in [`data/inventory.md`](data/inventory.md) |

---

## 5. Safety invariants (S1 to S10)

These are never relaxed or "temporarily bypassed". Changing one needs an ADR and a test that fails before the change and passes after.

| # | Invariant | Enforced by |
|---|---|---|
| S1 | Red-flag rules run **before** any model or booking step; recall on the eval set stays 100% | Rules node as the only edge out of intake, plus an eval gate |
| S2 | No diagnosis and no dose in any assistant-written patient text | Output guard plus red-team cases |
| S3 | Patient scope is applied **in SQL at retrieval**, from the verified login, never from a prompt or model output | Retriever takes an auth context, not a raw id |
| S4 | Every cited document must be in the caller's retrieved set | Deterministic post-check |
| S5 | A clinical note is `draft` until a doctor signs; drafts are invisible to patients, and the pharmacy sees only lines the doctor chose to send, never the note | Schema status, API visibility rules, tests |
| S6 | Signed notes are immutable; an edit is a new version with its hash in the audit log | Database trigger plus test |
| S7 | No medicine, molecule or dose appears unless the doctor said it; otherwise `[doctor to specify]`, and signing is blocked until named | Grounding check in code on every draft |
| S8 | All model calls go through one adapter; nothing identified should cross the boundary | Single adapter, no provider SDK imports elsewhere (the scrubber for real identified data is **not built**) |
| S9 | Audio is not retained | Audio is processed in memory and never written; the transcript retention job is **not built** |
| S10 | A person decides substitutions; the system only flags | No write path for substitutions; the doctor decides any change after a pharmacy decline |

---

## 6. How we know it works

| Layer | What exists | Result |
|---|---|---|
| Unit and API tests | `pytest` over services, API, data transforms and the database schema | 498 passing locally at the last full run |
| Real-browser tests | Playwright flows for patient, front desk, doctor and pharmacy, each in its own browser context | Passing |
| Find-my-doctor and records golden sets | 30 and 16 cases, including 3 hostile PDFs that try to hijack the assistant | With the offline stand-in model: 30/30 and 16/16, red-flag recall 100%, scope leaks 0 (recorded in [`infra/DEPLOY.md`](infra/DEPLOY.md)) |
| Scribe golden set | 46 cases: placement, grounded medicines, class-named-without-molecule, nothing dictated, prompt injection, stock flags, mixed Hindi-English, sign/reject/park/amend, and the pharmacy-review gates | 46/46 with the **offline rule-based drafter**. That proves the guards and the flow hold; it does **not** measure how well a real model structures a note |
| Negative controls | Gates are shown to fail when a leak or a missed red flag is injected; the signing gate, the dispense-before-sign check, grounding and the metadata scrubber each have a mutation check | Each fails its tests when removed |

Not yet measured, and said so plainly: real-model accuracy on the scribe set, drug-name accuracy from speech, latency percentiles on free-tier hosting, judged answer faithfulness. See [`memo/MEMO.md`](memo/MEMO.md), which lists every unmeasured target as `TODO-MEASURE` rather than guessing.

---

## 7. Decisions and trade-offs

The headline decisions (the full reasoning is in [`docs/DECISIONS.md`](docs/DECISIONS.md) and [`docs/adr/`](docs/adr/)):

- **A draft is a database row, not a graph pause (scribe).** It survives restarts and doubles as the "unfinished drafts" list. A LangGraph interrupt is still used where it fits (picking a slot).
- **Rules before models.** The model never decides whether something is an emergency.
- **Pharmacy review before signing** (owner's decision): the doctor must see the pharmacy's answer before signing, so the pharmacy sees lines early. To keep S5 true, that only happens when the doctor clicks Send, and only lines travel, never the note. A line the doctor edits after sending becomes a new line that must be sent again, so a doctor cannot sign something the pharmacy never reviewed.
- **Metadata-only tracing.** Prompts and answers stay out of Langfuse even for synthetic data, so the rule does not silently break the day real data arrives.
- **Free-tier hosting is a demo choice, not a claim.** Residency is not claimed; a production release needs in-region hosting.
- **No "sign anyway" override.** If the pharmacy is unavailable the doctor cannot sign a note with medicines. That is the rule as specified; an override would be a separate, audited decision.

---

## 8. AI and platform glossary

Plain-language definitions of the terms used in this repo and its docs.

**Agent / agentic.** A program in which a language model helps decide the next step (call a tool, ask a question, stop) instead of only answering once. Here the agent is bounded: rules and code decide the safety-critical steps, and a human signs anything clinical.

**LLM (large language model).** A model trained on text that predicts the next token. Used here for the fuzzy steps only: mapping symptoms to a specialty and turning dictation into a structured draft.

**Token.** The unit of text a model reads and writes (roughly three-quarters of a word). Cost and limits are counted in tokens.

**Prompt / system prompt.** The instructions and context sent to a model. A prompt can be argued with; a SQL filter cannot, which is why safety rules are code, not prompt text.

**Structured output / JSON schema.** Forcing the model to reply in a fixed shape (for example `{specialty, confidence}`) that code validates with `pydantic`. If validation fails, the adapter returns a safe fallback.

**Fallback.** What a model call returns when it fails (timeout, bad JSON, spend cap): the schema's empty defaults, so a model failure never breaks a workflow.

**LLM adapter (egress adapter).** The single module through which every model call passes. It enforces a schema, timeout, fallback, trace id and daily cost cap, and keeps the provider swappable. No other code may import a provider SDK.

**OpenRouter.** A gateway giving one OpenAI-compatible API to many models; the stack's chat-model route.

**Hallucination.** A model stating something plausible that is not supported by its input. Controlled here by **grounding**.

**Grounding.** Checking, in code, that every claim in a model's output is backed by the source. In the scribe, a medicine, molecule or dose that the doctor did not say is dropped or replaced by `[doctor to specify]`.

**Guardrail.** A control that limits what a system may do or say (red-flag gate, no-diagnosis filter, scope guard). Here guardrails are tested code, each with a red-team case that fails if the guardrail is removed.

**Prompt injection.** Hidden instructions in user or document text that try to redirect the model ("ignore previous instructions..."). The eval sets include hostile PDFs and dictations carrying injected instructions.

**Red flag (clinical).** A symptom pattern that may be an emergency (for example chest pain with sweating). Here a rules engine, not a model, checks for them first.

**Human in the loop (HITL).** A step where a named person must approve before an effect becomes real. Doctors sign notes; pharmacists decide substitutions.

**Interrupt / checkpoint (LangGraph).** A graph can pause at a node, save its full state in a database (the **checkpointer**), and resume later from any server. Used so the API stays stateless while the patient decides.

**LangGraph.** A library for building stateful, multi-step model workflows as graphs of nodes and edges.

**RAG (retrieval-augmented generation).** Answering from retrieved source passages instead of the model's memory: retrieve relevant chunks, give them to the model, cite them.

**Chunking.** Splitting a document into passages (here by section) small enough to embed and retrieve precisely.

**Embedding.** A list of numbers (a vector) that represents the meaning of a text, so similar meanings sit close together. Model: `bge-m3`, 1,024 dimensions, multilingual.

**Vector database / pgvector.** Storage and search of embeddings. `pgvector` adds a vector type to Postgres so relational filters and similarity search happen in one query.

**HNSW.** An approximate nearest-neighbour index that makes vector search fast. **Cosine similarity** is the closeness measure used.

**Row-level security (RLS).** Postgres rules that decide which rows each role may see or change, enforced inside the database.

**Scope leak.** An answer or a row shown to someone who does not own the data. The release gate is zero tolerance: one leak fails the build.

**Citation.** The source document and page attached to an answer. A post-check blocks any citation that is not in the retrieved set.

**Idempotency key.** A client-generated id sent with every write so retrying the same request does not repeat the action (no double bookings).

**Faithfulness.** How well an answer sticks to its sources; one of the measures in the records evaluation.

**Golden set / eval set.** A fixed list of test cases (`input`, `expect`, `must_not`) used to score a workflow repeatedly as it changes.

**Red-team set.** Cases written to break the system on purpose (injection, other people's data, requests for a dose).

**LLM-as-judge.** Using a model to grade another model's answers. Only trusted after calibrating against human-graded samples, and never the only gate.

**ragas.** An evaluation library for retrieval-augmented systems (faithfulness, answer relevance).

**Mutation check.** Deliberately removing a guardrail to confirm the tests fail without it.

**Offline / stand-in model.** A deterministic, rule-based or fake model used in tests and local work. A pass against it proves the guards and flow, not real-model quality.

**STT (speech to text) / Whisper.** Converting audio to text. Whisper is OpenAI's open speech model; here a hosted version on Cloudflare, called in 30-second pieces.

**SOAP note.** A standard clinical note structure: Subjective (what the patient reports), Objective (findings), Assessment, Plan.

**Formulary / NLEM.** A formulary is the list of medicines an institution recognises. NLEM is India's National List of Essential Medicines (2022 edition used here).

**Molecule vs brand.** The generic active ingredient (paracetamol) versus a brand name (Crocin). Brands map to molecules through a small fixed table, not through the model.

**Zero data retention.** A provider's stated policy of not keeping inputs. Recorded as the provider's statement, not something verified here.

**PII / PHI.** Personally identifiable information, and personal health information. **De-identification (scrubbing)** removes them before text leaves the boundary; **Presidio** is a library for detecting them. Not built for real data here.

**DPDP Act.** India's Digital Personal Data Protection Act, 2023: consent, purpose and retention duties for personal data.

**ABDM / ABHA.** India's Ayushman Bharat Digital Mission and its patient health ID. Treated as an extension, not core.

**FHIR.** A standard for exchanging health records between systems (the hospital information system is read-only over FHIR in the target design).

**MCP (Model Context Protocol).** A standard way to expose tools to a model; the target tool abstraction so stock feeds can be swapped without touching a graph.

**Tracing.** A record of what a request did, step by step, with timings. A **trace** holds **spans** (a step), **generations** (a model call, with tokens and cost) and **events** (a marker). **OpenTelemetry** is the open standard; **Langfuse** is the tracing product used here, configured to record metadata only.

**ADR (architecture decision record).** A short document giving a decision, the options considered and what would change the decision.

**FDE (forward-deployed engineer).** An engineer embedded with a customer to turn an ambiguous problem into a working, governed system and to hand over the reasoning along with the code.

**Steering review.** The checkpoint where a committee watches a demo, questions the design and walks through the ADRs.

---

## 9. Run it

Requirements: Python 3.12, [`uv`](https://docs.astral.sh/uv/), Docker. Node is only needed to change styles.

```bash
uv sync                                   # exact pinned versions
cp .env.example .env                      # fill nothing in: defaults use fake model, fake embeddings, fake speech
docker compose -f infra/docker-compose.yml up -d     # Postgres + pgvector
uv run python data/migrate.py             # apply migrations
uv run pytest                             # needs the local database
uv run ruff check . && uv run ruff format --check .
uv run python -m evals.w3                 # the 46 scribe cases (offline drafter)
uv run python -m evals.run --inproc --set all   # the find-a-doctor and records sets
```

Backends are chosen by environment variables, so the same code runs offline and live:

| Variable | Values | Meaning |
|---|---|---|
| `LLM_BACKEND` | `fake` (default) / `openrouter` | Chat model; `openrouter` needs `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` |
| `EMBED_BACKEND` | `fake` (default) / `cloudflare` | Embeddings |
| `STT_BACKEND` | `fake` (default) / `cloudflare` | Speech to text (the fake returns a fixed sentence and does not listen) |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` | unset (default) / set | Traces to Langfuse, metadata only; `TRACING=off` forces it off; `uv run --env-file .env python -m services.agent.tracing` sends a test trace |
| `AUTH_MODE` | `stub` / `supabase` | The staff pages (front desk, doctor, pharmacy) need real Supabase accounts |

Deploying to Vercel and Supabase, creating staff accounts and every environment variable are in [`infra/DEPLOY.md`](infra/DEPLOY.md). Never put keys in the repo or in chat; secrets live only in the git-ignored `.env` and the hosts' secret stores.

---

## 10. Repository map

```
api/            FastAPI app, auth and roles, idempotency, error shapes, appointments, profile
services/
  agent/        shared: LLM adapter, embeddings, speech-to-text, tracing, checkpointer, database
  scheduling/   W1: red-flag rules, specialty match, graph, booking, front desk
  records/      W2: ingest, chunk, embed, retrieve, answer, safety, audit, consent
  scribe/       W3: drafter, grounding, stock flags, review/sign service, pharmacy and patient views
data/           migrations (append-only), seed, transforms and tests, NLEM medicine CSV, synthetic generators
evals/          golden sets (w1, w2, w3), runners, structural tests, run outputs
web/            static pages and app.js; web/tests holds the real-browser tests
ui/             Tailwind v4 stylesheet source that builds web/style.css
infra/          docker compose and the deploy runbook
memo/           executive memo and demo script
docs/           PRD, architecture, rules, design, decisions, ADRs, tasks, memory
AI-COLLABORATION.md   what the AI agents proposed, what was rejected, what they got wrong
```

Start with [`docs/MEMORY.md`](docs/MEMORY.md) (state and decisions), then [`docs/RULES.md`](docs/RULES.md) (binding rules), [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) and [`docs/PRD.md`](docs/PRD.md).

---

## 11. Known limits and what comes next

**Unproven or unbuilt (stated so nobody has to discover it):**
- Not clinically validated. A clinician must review the red-flag rules, specialty crosswalk and Hindi-English wording; a doctor and a pharmacist must review the scribe cases, stock thresholds and brand table.
- No real model has drafted a scribe note against the 46 cases; speech-to-text has not been tried against real recordings, so drug-name accuracy is unknown.
- The scrubber for identified text (S8) and the transcript retention job (S9) are not built. Until they are, **only synthetic data is acceptable**.
- Hosting is not India-resident; stock is a synthetic table with no real feed; SMS is a mock; the NLEM source and licence still need verification.
- Free-tier behaviour: backends sleep when idle and the database pauses after a week of inactivity, so the first request can be slow.

**Next:** read real Langfuse traces (the keys are the owner's to add); run a real model on the scribe set; measure Whisper on synthetic dictation; in-region hosting and the scrubber before any real data; clinician and pharmacist review.

---

*Fictional client, people and figures. Synthetic data only. Not clinically validated.*
