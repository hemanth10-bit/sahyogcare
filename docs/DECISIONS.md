# DECISIONS — Architecture trade-offs for the Core build

Status: **ALL 13 DECISIONS RESOLVED 2026-10-29** (see the Approval log at the bottom; where it differs from a recommendation in the body, the log and the "DECIDED" blocks win). The sections below keep the original options for the record. Once approved, each entry becomes an ADR under `docs/adr/` (template in deck p.53) and is logged in [MEMORY.md](MEMORY.md).

**Build target:** Core tier (≈ 38 h): W1 Find-my-doctor + W2 My records, deliverables D1–D5, 30 eval cases per workflow, red-flag recall 100%, zero scope leaks, memo and 6-minute demo. W3 scribe, model routing, MCP server and load test are Pro/Architect and out of this build.

**Environment facts that constrain the options** (checked 2026-10-29): Docker 29 and uv present; `psql`, `tesseract` absent; system Python is 3.14; **no LLM API key and no Kaggle credentials on this machine**.

How to read each entry: options, what each costs you, my recommendation, and what would make me change it.

---

## ADR-01 Deployment shape for the Core build (D6 draft)

| Option | Gains | Costs |
|---|---|---|
| **A. Hybrid, local-first** (everything in Docker Compose on the laptop; stands in for the in-region VPC; the only external call is a de-identified LLM call through the egress scrubber) | Matches the residency mandate and shows the egress boundary the CIO asked for; zero cloud setup; cheap | Two estates in principle (a local stack proves the shape, not real in-region hosting); demo depends on an LLM API being reachable |
| B. Fully on-prem (local model for everything) | Strongest residency story; no external calls | Weak model quality and hardware needs; slower to first value; hides the egress design that is being scored |
| C. Public cloud + public LLM | Fastest, best models | Weak residency; contradicts the board's constraint; fails the CIO's proof point |

**Recommend A.** The identified-data constraint is the deciding criterion. **Switch trigger:** if de-identified text degrades output quality (deck assumption #5) or the client answers D2-Q4 with "on-prem only", move the LLM to a local model behind the same adapter.

## ADR-02 LLM provider and the vendor-neutral wrapper

The deck requires a swappable vendor. The open question is which provider we start on and how thick the wrapper is.

| Option | Gains | Costs |
|---|---|---|
| **A. Thin own interface** (`LLMClient` protocol with `generate_structured(schema, messages)`), one real adapter (Anthropic) + one deterministic fake for tests/evals | Small, readable, no extra dependency; graphs never import a vendor SDK (rule S8); fake makes CI offline and free | We maintain adapters ourselves; features like streaming and fallbacks written by hand |
| B. LiteLLM as the abstraction | Many providers for free; built-in fallbacks | Another dependency that sits on the PHI egress path; harder to audit exactly what leaves; its own logging/telemetry must be locked down |
| C. LangChain chat-model classes | Native to LangGraph examples | Heavier abstraction; leaks provider quirks into graphs; breaks "swap without touching graphs" in practice |

**Recommend A with Anthropic as the first adapter.** **Needs from you:** an API key supplied via environment (never committed). Without one, the build runs on the fake client only and live-model evals can't be measured. **Switch trigger:** a second real provider is needed in week one → reconsider B.

> **DECIDED 2026-10-29 (user): Option A, with an OpenRouter adapter instead of a direct Anthropic one.** One OpenAI-compatible adapter configured by `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`; pointing it at OpenAI or Anthropic's OpenAI-compatible endpoint is a config change. A small, cheap model with a large context window is the default; exact model chosen at build time from OpenRouter's live model list, not from memory.
>
> **Trade-offs accepted with this choice:**
> - **Extra hop on the egress path.** OpenRouter is an intermediary in front of the model vendor. The scrubber (rule S8) is therefore mandatory on every call; set OpenRouter's data-policy options to deny prompt logging/training where available, and verify the setting rather than assume it.
> - **Smaller model = weaker on edge cases.** Triage accuracy (target ≥ 85%), faithfulness (≥ 0.9) and strict JSON output are the metrics at risk. Mitigation: schema-validated outputs with retry, deterministic rules carrying the safety-critical work, and measuring on the eval set before claiming any number.
> - **$5/day cap.** Needs a per-run cost meter and a hard daily budget guard in the wrapper that refuses calls once reached (degrading to the human queue, as designed), plus the fake client for routine test runs so evals don't burn budget.
> - **Provider variability.** OpenRouter can route the same model ID to different backends with differing limits; pin the provider where the option exists and record the model ID and check date in the ADR.
> - **Key handling.** Key lives only in a git-ignored `.env`; never pasted into chat or committed.

## ADR-03 Embeddings: local model vs hosted API

Deck sizing assumes **1,024 dimensions**.

| Option | Gains | Costs |
|---|---|---|
| **A. Local open model** (e.g. BGE-M3, 1,024-dim, runs in-process) | Report text is identified data and **never leaves**, so no scrubbing needed on the ingest path; no per-call cost; matches deck dimension; multilingual (Hindi/Marathi later) | ~2 GB download; slower on CPU (60k chunks takes minutes to tens of minutes); heavier container |
| B. Hosted embedding API | Fast, no local compute | Report chunks are PHI: would need scrub-then-embed (degrades retrieval of values like lab numbers) or break residency; per-call cost |

**Recommend A.** Residency beats speed; ingest is async anyway. **Switch trigger:** CPU ingest breaks the 60-s-per-PDF acceptance criterion → add a smaller local model or batch on GPU, not a hosted API.

> **REVISION REQUESTED 2026-10-29 (user): host embeddings in the cloud on a free tier / trial with no credit card, and host the frontend free as well.** Superseded options and findings are in the table below and in ADR-13. **Not yet decided; awaiting the user's pick.**
>
> | Cloud option | Gains | Costs / unverified |
> |---|---|---|
> | **Cloudflare Workers AI** (hosted embeddings) | Free daily allowance (sources say 10,000 "Neurons"/day on the free plan, resetting 00:00 UTC; overage fails rather than bills unless you add a card); no model to host | bge-m3 availability and its per-call Neuron cost are **unverified**; a forum user reported hitting the free cap quickly while embedding; 60k chunks may take several days or need a smaller corpus; a different model/dimension than the deck's 1,024 may force a schema change |
> | **Self-host the model on a free CPU host** (e.g. a Hugging Face Space or Render free service) | Same model for ingest and queries; no per-call limit | Render's free instance is reported as **512 MB RAM**, too small for a ~2 GB model; Hugging Face Spaces free tier **not verified** (search returned nothing); cold starts and sleep-on-idle |
> | **Hybrid: embed the bulk locally once, host only query-time embedding in the cloud** | Ingest of ~60k chunks isn't limited by a daily cap | Needs the *same* model at query time, so a hosted copy of that model is still required; extra moving part |
>
> **Residency consequence (must be stated, not hidden):** free tiers found are not shown to be India-resident, so with them the system **cannot claim the "identified data stays in India" mandate**. This is tolerable *only* because the Core data is public or synthetic (ADR-04). The memo and demo must say that production would run in-region and that the cloud free tier is a demo stand-in. Embedding hosting must stay behind an interface so it can move in-region.
>
> **VERIFIED against official pages, 2026-10-29** ([Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/), [bge-m3 model page](https://developers.cloudflare.com/workers-ai/models/bge-m3/), [Hugging Face Spaces overview](https://huggingface.co/docs/hub/spaces-overview)):
> - Workers AI free allocation is **10,000 Neurons/day**, resetting 00:00 UTC. Exceeding it makes calls **fail with an error** (no surprise bill). Paid plan needed only above that. The pricing page doesn't mention a card; **whether account signup asks for one is still unconfirmed**, so check at signup.
> - **`@cf/baai/bge-m3` is available**, multilingual, 60,000-token context, at **1,075 Neurons per million input tokens**, so the free tier covers **about 9.3M tokens/day**. The page does not state the embedding dimension; bge-m3 is normally 1,024, so our first task is a test call that checks it.
> - **Back-of-envelope (my estimate, not sourced):** 60,000 chunks × ~300 tokens ≈ 18M tokens ≈ 19,000 Neurons ≈ **2 days** of free allowance. Query-time embedding is negligible. A 500-PDF subset (~15k chunks) fits in **one day**. The tokens-per-chunk figure is a guess to be measured.
> - **Hugging Face Spaces is ruled out for hosting the backend or a model:** Docker and Gradio Spaces **require a paid plan**; only Static Spaces are free. (Free CPU is 2 vCPU/16 GB, but you can't create a Space on it without paying.) Free spaces also sleep when idle.
>
> **Resulting recommendation: Cloudflare Workers AI with `bge-m3`**, behind an `Embedder` interface. Costs accepted: not India-resident (see residency note); daily cap means ingest is spread over ~2 days or run on a subset; a hard dependency on one vendor's free policy, which can change; if the dimension isn't 1,024 the schema changes.

## ADR-04 Data estate: real Kaggle sets vs fully synthetic first

| Option | Gains | Costs |
|---|---|---|
| **A. Synthetic-first, public sets layered in** (generate doctors/slots/PDFs/transcripts now; load the five Kaggle sets when credentials exist) | Unblocks the build today; generated layer is required anyway (500 doctors, ~480k slots, 2,000 PDFs); no real data risk | D4/D5 counts for the public sets stay "pending" until loaded; specialty crosswalk quality depends on the Disease-Symptom set |
| B. Wait for Kaggle credentials and load all five first | Matches the deck sequence exactly | Blocks all later work; needs your Kaggle account/API token |
| C. Synthetic only, skip public sets | Simplest | Scores lower on data-estate work; crosswalk and formulary lose their real grounding |

**Recommend A.** Core needs the no-shows, symptom and medicine sets only lightly (W1 needs the symptom→specialty crosswalk; W3 stock/formulary is Pro). **Needs from you (when ready):** a Kaggle API token, or confirm we proceed without. Slot calendar is built by plain code, no LLM involved (a calendar is arithmetic).

> **DECIDED 2026-10-29 (user): Kaggle public sets plus the generated layer, as the deck designs it.** (An earlier same-day choice of "synthetic only" was reversed by the user.)
>
> **Trade-offs accepted with this choice:**
> - **Needs your Kaggle API token** (`~/.kaggle/kaggle.json` or `KAGGLE_USERNAME`/`KAGGLE_KEY`). None exists on this machine yet. Public-set work can't start until it does.
> - **To avoid blocking, the generated layer is built in parallel**: doctors, slots, report PDFs and transcripts don't depend on Kaggle. Only the public-set loads wait for the token.
> - **Licensing.** The No-Shows set is CC BY-NC-SA 4.0 (non-commercial, share-alike); each set's exact licence and row count is recorded in `data/inventory.md` before any row is used. The deck's "about" sizes are unverified.
> - **More cleaning work, but real grounding.** Each source has known mess (negative ages, template headers, wide symptom columns); each cleaning step gets a passing check. In return the crosswalk, medicine names and specialties come from real columns, not our imagination.
> - **Core uses the sets lightly.** Symptoms→specialty feeds W1; transcriptions seed the report PDFs for W2; no-shows feeds slot logic. The medicine set matters for W3 (Pro), so loading it in Core is optional.
> - **Not real patient data.** These are public or synthetic, but the coding-agent rule still holds: work from the generated and public layers only.

## ADR-05 Booking semantics: write directly vs propose holds

Source of truth for the appointment book is the open question D2-Q5.

| Option | Gains | Costs |
|---|---|---|
| **A. Write bookings in our own store**, transactionally, with idempotency key and unique slot constraint; front desk can override | Meets "booking confirms by SMS, idempotent, overridable"; testable end to end; no dependency on the legacy HIS (which is read-only anyway) | If the client's real source of truth is elsewhere, we create a second book: a reconciliation problem |
| B. Propose holds that front desk confirms | Safe against a hidden source of truth; keeps humans in the loop | Breaks the "book in under 3 minutes, no phone" outcome unless front desk is instant; adds a human step to every booking |

**Recommend A**, noting the HIS is read-only so there is no writable external book in scope. **Switch trigger:** D2-Q5 answer names another system → keep the schema, change the booking tool to propose a hold.

## ADR-06 Red-flag screening design

| Option | Gains | Costs |
|---|---|---|
| **A. Deterministic rules first, LLM second** (deck design). Rules are a versioned file; LLM only runs when rules don't fire, and can only escalate, never clear | Recall can be asserted at 100% on the eval set; auditable; the model cannot talk the system out of an emergency | Rules over-trigger (more false emergencies); the list needs clinician sign-off; keyword rules miss paraphrase/Hindi, so the LLM pass is the net for those |
| B. LLM only | Better on paraphrase | Cannot guarantee recall; fails the CMO's proof point |

**Recommend A.** **Caveat to decide consciously:** I am not a clinician. The rules list is a **demo-grade draft** built from the deck's examples and common emergency presentations, and it must be reviewed by a medical professional (the CMO persona) before any real use. We will say so in the repo and the memo.

## ADR-07 Patient-record isolation: where the filter lives

| Option | Gains | Costs |
|---|---|---|
| **A. SQL filter in the retrieval query + Postgres row-level security as defence in depth** | Survives a bug in app code; "a prompt can be argued with, a SQL filter cannot"; red-team test can prove it | RLS adds setup and per-request session settings; harder to debug; small performance cost |
| B. SQL filter only | Simpler | One missed code path leaks data; no second layer |
| C. Filter in application code after retrieval | Easiest | **Rejected**: leaks across tenants inside the top-k; violates S3 |

**Recommend A.** Complexity is real but the downside risk (a patient seeing another's report) is the project's worst failure. **Switch trigger:** RLS interacts badly with pgvector HNSW filtering (recall drops under a selective filter) → keep RLS and add per-patient partial indexes or iterative scan settings; don't drop the filter.

## ADR-08 Authentication

| Option | Gains | Costs |
|---|---|---|
| **A. Local dev OIDC-style JWT issuer** (signed short-lived tokens, OTP stubbed; real validation code path) | Exercises the auth-context-into-graph-state design without running an IdP; small | Not production identity; OTP is a stub; must be swapped for a real OIDC provider later |
| B. Run Keycloak in Compose | Real OIDC | Heavy; time sink for a 38-hour tier; adds nothing the graph logic tests |
| C. No auth in Core | Fastest | Cannot prove scope comes from auth context (rule S3), so the core claim fails |

**Recommend A.** **Switch trigger:** the client wants an actual IdP in the demo → adapter swap, validation code unchanged.

## ADR-09 Async ingest: queue technology

| Option | Gains | Costs |
|---|---|---|
| **A. Postgres-backed job table + a worker process** (`SELECT … FOR UPDATE SKIP LOCKED`) | No new infrastructure; job id and status endpoint are just rows; transactional with the document row | Not built for high throughput; we write retry/backoff ourselves |
| B. Celery/Redis (or RQ/arq) | Mature retries, scheduling, scaling | New moving parts for ~2,000 PDFs of synthetic data; Redis needed anyway only for the 30 s slot cache (Pro) |
| C. FastAPI `BackgroundTasks` | Trivial | Dies with the process; no status or retry; violates "never hold HTTP open" cleanly only half-way |

**Recommend A.** Fits Core scale (9,000 appointments/day does not need a distributed queue; ingest is the slow path). **Switch trigger:** the Architect load test shows queue contention → move to B behind the same job interface.

## ADR-10 PDF text extraction and OCR

| Option | Gains | Costs |
|---|---|---|
| **A. Embedded-text extraction (pypdf/PyMuPDF) with local OCR fallback (Tesseract)** | Everything stays in-region; Core's acceptance criterion is *text* PDFs; fallback covers scans | Tesseract must be installed (inside the container image, not on your laptop); OCR accuracy on poor scans is limited; clinical tables extract poorly |
| B. Cloud OCR service | Higher accuracy | Sends identified documents out. Violates S8. **Rejected** |

**Recommend A.** Core only guarantees text PDFs; the synthetic PDFs we generate are text-based, so OCR is a tested fallback, not the main path.

## ADR-11 Orchestration state and Python runtime

| Option | Gains | Costs |
|---|---|---|
| **A. LangGraph + AsyncPostgresSaver; Python 3.12 pinned via uv** | Matches the deck's required stack and the interrupt/resume design; 3.12 avoids early-adopter breakage in dependencies on the newest Python | Must manage a separate interpreter from the system's 3.14; pins need a re-check (the deck's versions were not verified by us) |
| B. In-memory checkpointer for speed | Easy tests | Loses the "run pauses and any replica resumes" proof; not acceptable for the demo |
| C. System Python 3.14 | No extra install | Risk that ML/PDF/vector wheels lag; time lost to build errors |

**Recommend A.** **Switch trigger:** the dependencies all publish 3.13/3.14 wheels and a smoke test passes. Then raise the pin.

## ADR-12 Scope and sequencing

| Option | Gains | Costs |
|---|---|---|
| **A. Eval-first vertical slices**: D1/D3 docs → schema + synthetic data → eval sets → W1 → W2 (deck order) | Follows rule 1; every graph has a failing test before code; lowest rework | Slower to first visible demo |
| B. Build W1 and W2 UI-first | Faster visuals | Violates the house rules; unmeasurable quality; the AI-collaboration gate still applies |

**Recommend A.** Core's UI is **minimal**: an API plus a thin web page for the patient flow and one for front-desk queue, enough for the six-minute demo. A polished front end is out of Core.

---

## ADR-13 Free-tier hosting for the demo (added 2026-10-29 at the user's request; affects ADR-01)

Goal: everything reachable online, free, no credit card. Findings are from secondary web sources (searched 2026-10-29) and **must be confirmed on each provider's own page before we depend on them**. Whether a card is required at signup was **not confirmed for any provider below**.

| Layer | Candidate | What the sources say | Risks |
|---|---|---|---|
| Frontend | **Cloudflare Pages** | Unmetered static bandwidth, 500 builds/month; described as the most generous | Static only; API calls go to the backend (CORS) |
| Frontend | Vercel Hobby | ~100 GB/month bandwidth; non-commercial use only | Throttling at limits |
| Frontend | Netlify | Credit model (~300 credits/month); sites pause when exhausted | Least predictable |
| Database + pgvector | **Supabase free** | 500 MB database, 2 active projects, **paused after 1 week of inactivity**, Mumbai region listed | 500 MB may not hold 60k × 1,024-dim vectors (~246 MB) plus chunk text (~72 MB) and slots (~38 MB) with HNSW index overhead; a report says Mumbai restore/create issues, so check status first; pause mid-demo |
| Backend (FastAPI + worker) | **Render free web service** | 750 hours/month, ~512 MB RAM, reported sleep on idle | 512 MB is tight for LangGraph + PDF libs; cold start of tens of seconds; its free Postgres reportedly **expires after 30 days**, so don't use it for the DB |

**VERIFIED against official pages, 2026-10-29** ([Supabase pricing](https://supabase.com/pricing.md), [Render free tier](https://render.com/docs/free), [Cloudflare Pages limits](https://developers.cloudflare.com/pages/platform/limits/)):
- **Supabase free:** 500 MB database per project, 2 active projects, 5 GB egress, **pauses after one week of inactivity**. The page doesn't mention pgvector or a card; pgvector support must be confirmed by a test (`create extension vector`).
- **Render free web service:** **spins down after 15 minutes idle; wake-up takes about one minute**; 750 instance hours/month; **free Postgres expires 30 days after creation** (don't use it). RAM/CPU are **not stated** (the earlier "512 MB" was from a blog; treat as unconfirmed). The page doesn't say a card is required, but exceeding outbound bandwidth without a payment method suspends free services for the month.
- **Cloudflare Pages free:** 500 builds/month, 20,000 files/site, 25 MiB per asset; no bandwidth limit stated. Whether Pages Functions are on the free plan is unconfirmed, so we use none: the frontend stays plain static files calling the backend.

**⚠ Conflict with ADR-03 (full 60k-chunk corpus) — my estimate, not sourced:**
60,000 × 1,024-dim float32 vectors ≈ 246 MB; an HNSW index stores the vectors again, ≈ 250 MB; plus chunk text ≈ 72 MB, slots ≈ 38 MB, and other tables. That is **≈ 600+ MB against a 500 MB cap**, so the full corpus **does not fit at full precision**. Ways to fit:

| Fit option | Gains | Costs |
|---|---|---|
| **Half-precision vectors (`halfvec`) + full corpus** | Halves vector and index size (≈ 125 MB each), so total ≈ 400 MB | Tight margin with checkpoints/audit/jobs growing; small recall loss; needs a pgvector version that supports halfvec (to test) |
| **500-PDF subset at full precision** | ≈ 15k chunks → ≈ 60 MB vectors + ≈ 60 MB index: comfortable; also fits Cloudflare's one-day embedding allowance | Smaller corpus; the "≥ 5 candidate chunks per eval case" check has less to draw on |
| Bigger DB elsewhere | No compromise on size | Needs another provider we haven't verified; likely a card |

**Backend shape:** no worker host is verified free, so the Postgres-backed job worker (ADR-09) runs **inside the same web service** as a background loop for the demo. Cost: when the service sleeps, ingest stops, and a heavy ingest competes with request handling. Locally (Docker Compose) it remains a separate process.

**Cross-cutting trade-offs of going cloud-free:**
- **Cold starts and pauses** break the "< 4 s p95 triage" target on the first request after idle; measure warm and say so.
- **The deck's p95 and 99.5% availability targets can't be honestly claimed** on free tiers; report measured figures with the hosting caveat.
- **Postgres checkpointer and the job-queue table** (ADR-09) live in the cloud DB, so the 500 MB cap covers them too (checkpoint purge becomes mandatory early).
- **Secrets** (OpenRouter key, DB URL) go in each host's secret store, never in the repo.
- **Local stays the dev path**: Docker Compose still runs the full stack offline; cloud is the demo path. Both from the same code.
- **Row-level security (ADR-07)** works on Supabase Postgres, but its API layer must not be exposed directly to browsers; only our backend talks to the database.

## Summary of recommendations

| ADR | Decision | Biggest trade-off accepted |
|---|---|---|
| 01 | Hybrid, local-first | Local stack proves shape, not real in-region hosting |
| 02 | Thin own LLM wrapper, Anthropic adapter + fake | We maintain adapters; **requires your API key** |
| 03 | Local embeddings (1,024-dim) | Slower ingest, ~2 GB model |
| 04 | Synthetic-first, public sets layered in | Public-set counts pending **Kaggle token** |
| 05 | Write bookings in our store | Possible second book if client's truth lives elsewhere |
| 06 | Rules first, LLM second; draft list needs clinician review | More false emergencies; not clinically validated |
| 07 | SQL filter + RLS | Setup complexity, HNSW filtering interaction |
| 08 | Dev JWT issuer, stubbed OTP | Not production identity |
| 09 | Postgres job table | Not for high throughput |
| 10 | Local text extraction + Tesseract fallback | Weak on poor scans and tables |
| 11 | LangGraph + Postgres saver on Python 3.12 | Extra interpreter; unverified pins |
| 12 | Eval-first slices, minimal UI | Slower to a visible demo |

## Approval log

| ADR | Status | Decided by | Date | Notes |
|---|---|---|---|---|
| 02 | **accepted (modified)** | user | 2026-10-29 | OpenRouter via OpenAI-compatible adapter; small model; $5/day cap |
| 04 | **accepted (modified)** | user | 2026-10-29 | Kaggle public sets + generated layer; Kaggle token needed; reversed an earlier "synthetic only" pick |
| 03 | **accepted (modified)** | user | 2026-10-29 | Cloudflare Workers AI `bge-m3` behind an `Embedder` interface; test call must confirm 1,024 dims; not India-resident, acceptable only for public/synthetic data. **Corpus narrowed to ~500 PDFs (~15k chunks) by the ADR-13 decision**, so it fits Supabase's 500 MB and one day's embedding allowance |
| 13 | **accepted** | user | 2026-10-29 | Cloudflare Pages (static) + Render free web service (API + in-process job loop) + Supabase free (Postgres + pgvector, full-precision vectors). Must test: pgvector enabled, DB size after load, cold-start behaviour |
| 01 | **superseded by 02/03/04/13** | – | 2026-10-29 | Effective shape: Docker Compose locally for development; free cloud for the demo; only de-identified text reaches the LLM. Residency mandate not claimable in the demo |
| 05 | **accepted** | user | 2026-10-29 | Bookings written in our own store: transactional, unique slot, idempotency key, front-desk override. Risk accepted: a second appointment book if the client's source of truth is elsewhere (revisit on D2-Q5) |
| 06 | **accepted** | user | 2026-10-29 | Versioned deterministic rules run first; LLM runs only if no rule fires and can only escalate, never clear. Risks accepted: over-triggering; rule list is demo-grade and **not clinically validated** (needs medical review before any real use; must be stated in repo and memo); keyword gaps (e.g. Hindi) covered only by the LLM pass |
| 07 | **accepted** | user | 2026-10-29 | SQL patient filter (scope from auth context only) + Postgres row-level security as second layer. Costs accepted: setup/debug complexity, per-request session settings; if HNSW recall drops under filtering, add per-patient partial indexes, never drop the filter. Browser never talks to Supabase directly |
| 08 | **accepted** | user | 2026-10-29 | Own short-lived signed-token issuer with real validation path and **stubbed OTP**. Costs accepted: not production identity; must be replaced by a real OIDC provider (adapter swap) before real use |
| 09 | **accepted** | user | 2026-10-29 | Postgres job table (`FOR UPDATE SKIP LOCKED`); worker is a separate process locally, an in-process loop on Render. Costs accepted: low throughput, hand-written retries, ingest pauses when the free service sleeps, finished jobs purged to save DB space |
| 10 | **accepted** | user | 2026-10-29 | Embedded-text extraction first; local Tesseract OCR fallback inside the container image; no cloud OCR (rule S8). Costs accepted: Tesseract memory/speed on Render free unverified (must test); weak on poor scans and tables |
| 11 | **accepted** | user | 2026-10-29 | LangGraph + Postgres checkpointer (no in-memory state); Python 3.12 pinned via uv. Costs accepted: second interpreter; deck package versions unverified, so re-check and pin with the date; checkpoints count against the 500 MB cap (purge rule needed) |
| 12 | **accepted** | user | 2026-10-29 | Eval-first vertical slices (docs → schema + data → 30 evals/workflow → W1 → W2); minimal static UI (patient flow, front-desk queue). Costs accepted: slower to a visible demo; plain front end; W3/doctor console out of Core |
