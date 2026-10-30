# ARCHITECTURE — Sahyog Care Companion

Status: Draft v0.1 (2026-10-29). Merges the *Technical Architecture Proposal* (docx) with the engagement deck (pptx). The deck says its diagrams must be corrected and re-issued rather than copied; §15 lists what was corrected or is still ambiguous.

---

## 1. Principles

1. **Deterministic first.** If the rule is known, write code; use the model only for the fuzzy step.
2. **Humans sign clinical acts.** The graph pauses; it never guesses.
3. **Identified data stays in-region.** Only de-identified text crosses the boundary.
4. **Guardrails are code and tests**, not sentences in a prompt. A prompt can be argued with; a SQL filter cannot.
5. **Vendor-neutral.** Models and stock feeds sit behind interfaces.
6. **Stateless API, stateful graphs.** All run state lives in the checkpointer so any replica can resume any thread.

## 2. Context view

```
 Patient (web/app)   Doctor console   Front desk/admin   Pharmacy desk   Compliance
          \               |                 |                 |              /
           +--------------+--------+--------+-----------------+-------------+
                                    |  HTTPS / REST
                     +--------------v---------------+
                     |   Sahyog Care Companion      |
                     +--+-----+-----+-----+-----+---+
                        |     |     |     |     |
        HIS (FHIR R4 RO)  Pharmacy  LLM API  STT   Identity (OIDC+OTP)  SMS gateway
                          stock feed (de-ID only)
```

## 3. Container view

Four tiers inside the in-region secure VPC, three systems outside.

| Tier | Components |
|---|---|
| Clients | Patient web app · Doctor console · Front desk & admin |
| Edge | API gateway: OIDC auth, rate limits, routing, audit headers |
| Services | Agent service (LangGraph 1.2) · Scheduling · Records (ingest + RAG) · Scribe (STT + notes) · Audit + consent |
| Stores | Postgres + pgvector · Object store (PDFs, audio, scrubbed text) · Queue + workers · Checkpoint store · Redis cache |
| Outside boundary | HIS (FHIR R4 read-only) · LLM API (de-identified text only) · Pharmacy stock feed (CSV or API) |

At this scale every service may use every store; an ADR records when that changes.

## 4. Stack (versions per deck p.39, checked 21 Oct 2026. Re-verify before pinning.)

| Concern | Choice |
|---|---|
| Orchestration | LangGraph 1.2.16; `langgraph-checkpoint-postgres` 3.2.0 (`AsyncPostgresSaver`) |
| API | FastAPI; gunicorn managing uvicorn workers; stateless behind a load balancer |
| Data | PostgreSQL + pgvector (HNSW, `vector_cosine_ops`); embeddings 1024-dim |
| Tools | MCP (`mcp` 2.3.0) as the tool abstraction |
| Tracing | Langfuse 5.0.3 (LangSmith is the alternative) |
| Evaluation | ragas 0.4.3 (judge calibrated on 20 human-graded samples first) |
| PII detection | presidio-analyzer 2.2.364 + custom recognisers for Indian phone and ABHA formats |
| Local STT (Pro) | faster-whisper 1.2.1 |
| Cache | Redis (slot availability, 30 s) |

## 5. Four-rung automation ladder

Four questions place every task: *Is the rule known and stable? Is the input bounded? What does a wrong answer cost and who notices? Who signs off before the effect is real?* Cost in patient harm or law puts a task on rung 4 whatever the model can do.

| Rung | Tasks |
|---|---|
| 1 Deterministic code | Slot still free · send confirmation · PDF-to-text · medicine in stock |
| 2 LLM-augmented | Symptoms → specialty · report Q&A · dictation → SOAP · "needs a doctor?" · red-flag screen (rules first, LLM second) · patient wording guardrail |
| 3 Agentic loop | Choose among candidate doctors/slots across facilities |
| 4 Human decides | Sign clinical note · pick substitute medicine |

D1 is accepted with the 12 client tasks above plus ≥ 6 found in discovery, each with the four answers recorded.

## 6. Workflows (compiled LangGraph graphs, one per workflow, built at start-up)

Node colours in the deck: glass = code, magenta = model, violet = tool, gold = waits for a human.

### W1 Find my doctor
`intake(symptoms, age)` → `red-flag check (rules)` → [red flag → **ER handoff**: emergency-desk ticket, 112 guidance, end run] → `match specialty (LLM, validated crosswalk)` → `shortlist with tools (doctors, slots, risk)` → `present options` → **`interrupt()` patient picks** → `book slot + notify`.
State: `messages, symptoms, age, red_flags, specialty, candidates, chosen_slot, booking_id, audit_ids`.
Unclear symptoms: ask one more question, then re-match. Confidence < 0.6 → one clarifying question; two low turns → front desk.

### W2 My records
- **A. Ingest (queue worker):** upload received → parse PDF (OCR fallback) → tag PHI (Presidio) → chunk by section → embed (batches of 64, cached by content hash) → index + link to patient. Token map stays on-prem.
- **B. Ask (interactive):** question + `patient_id` from auth context → scope guard → retrieve with SQL filter → grade context (weak → widen once) → answer with citations (`doc_id`, page) → safety check (no diagnosis) → respond or hand off.

### W3 Consultation scribe
`transcript (STT)` → segment speaker turns → draft SOAP (JSON schema enforced) → extract medicines → stock check (tool; A-Z formulary + stock table) → **`interrupt()` doctor review** → store + audit + notify.
Rejected → redraft with doctor's comments. Resume with `Command(resume=...)`. Timeout on interrupt parks the draft in the review queue. **Nothing writes to the record before the doctor's decision.** Audio deletion ≤ 24 h is a scheduled job, not a graph step.
State: `transcript, turns, soap_draft, medicines, stock_flags, doctor_decision, note_id, audit_ids`.

### Sequences
- **Booking:** `POST /triage` → gateway auth + limits → W1 runs to `interrupt()` → three doctors + slots returned → patient chooses `slot_id`, run resumes from checkpoint → `reserve(slot)` → single DB transaction → `appointment_id` → SMS → confirmed. The API stays stateless because the run pauses in the checkpointer.
- **Note signing:** upload audio → STT → W3 graph → stock tool → `interrupt()` draft → doctor signs/edits → persist note + audit event → scheduled audio delete.

## 7. Data model (Postgres)

| Table | Key columns |
|---|---|
| Patient | patient_id, abha_id, name, dob, phone, language |
| Consent | consent_id, patient_id, grantee_id, scope (LABS/ENCOUNTERS), purpose, expires_at |
| Document | doc_id, patient_id, type, uri, uploaded_at, phi_status |
| DocChunk | chunk_id, doc_id, page, text, embedding[1024] |
| Doctor | doctor_id, specialty_id, clinic_id, languages, synthetic |
| Specialty | specialty_id, name, red_flag_rules |
| Clinic *(added)* | clinic_id, … (owns slots and stock) |
| Slot | slot_id, doctor_id, clinic_id, starts_at, **capacity** |
| Appointment | appt_id, patient_id, slot_id, status, **idempotency_key** (UNIQUE) |
| Encounter | encounter_id, appt_id, started_at, transcript_uri |
| ClinicalNote | note_id, encounter_id, doctor_id, soap_json, status (draft/signed), signed_at, version, hash |
| Prescription | rx_id, note_id, medicine_id, dose, substitute_ok |
| MedicineStock | medicine_id, clinic_id, composition, price, qty, as_of |
| AuditEvent *(added)* | one row per read or write of any table: actor, role, purpose, record, time, trace_id |

14 tables = 14 data contracts (D4). Language-agnostic: no English-only enums or free-text assumptions in keys.

**Sizing (deck p.22):** vector index ≈ 246 MB float32 (60k chunks × 1024 × 4 B); chunk text ≈ 72 MB; slots ≈ 38 MB (480k rows); checkpoints tens of MB/day → retention rule required; audio ≈ 70 GB/day, deleted ≤ 24 h.

## 8. Data classes and the egress boundary

| Class | Examples | Leaves boundary? | Treatment |
|---|---|---|---|
| Direct identifiers | Name, phone, ABHA, photo | Never | Tokenise before any external call |
| Quasi-identifiers | DOB, pincode, rare condition | Only generalised | Age band; district |
| Clinical content | Diagnosis, medicines, labs | Only de-identified | Scrub then send; token map on-prem; re-identify on return |
| Operational | Slot times, specialties, stock | Yes | Plain; audit if tied to a patient |

**Mandatory egress scrubber** sits on the LLM adapter. It strips names, government IDs, phones, addresses and demographic markers. Replay 200 outbound payloads through a detector; expected hits = 0. Vendor terms: zero retention.

## 9. Identity, consent, access

- Identity via OIDC with OTP; short-lived tokens. The auth context (who, role, consent scope) travels into graph state; **a tool never trusts a `patient_id` the model typed**.
- Consent is a row, not a checkbox. Reads filter `expires_at > now()` so lapsed caregivers drop out automatically. A stored `ACTIVE/EXPIRED` column is derived and can go stale; the query must not rely on it alone (see §15).
- Audit: every read writes an AuditEvent; compliance's one query is a SELECT. Audit retained 1 year; append-only.

Access matrix (deck p.33), R = read, W = write:

| Resource | Patient | Caregiver | Doctor | Front desk | Pharmacist | Compliance |
|---|---|---|---|---|---|---|
| Own record | R | R while consent valid | R if treating | – | – | audit only |
| Any patient record | – | – | R if treating | demographics | – | audit only |
| Appointment book | own | own ward's | own slots | R/W | – | R |
| Note draft | – | – | W + sign | – | – | – |
| Signed note | R own | R with consent | R | – | – | – |
| Prescription lines | R | – | R | – | R | – |
| Audit log | own events | – | – | – | – | R all |
| Stock data | – | – | R | – | R/W | R |

## 10. Memory and guardrails

| Memory | Lives in | Expiry |
|---|---|---|
| Thread state | Postgres checkpointer | 30 days, then purged |
| Long-term store | KV keyed by patient (language, usual clinic) | Until changed |
| Retrieval memory | pgvector chunks | With the document, under consent |
| Operational cache | Redis | Slot availability 30 s |

| Layer | Controls |
|---|---|
| Input | Scrub identifiers from anything leaving; scan uploads for injected instructions; scope from auth context, never from the prompt |
| Model | Output schemas; no diagnosis/dosing in system prompt; each graph gets only the tools it needs |
| Output | Check every citation against retrieved chunks; escalate red flags; human signature for any clinical act |

Every guardrail has a red-team case that fails when the guardrail is removed.

## 11. Tool interoperability (MCP) and adapters

One MCP inventory tool contract; `CSVStockAdapter` (nightly batch) now, `RESTStockAdapter` later, **zero graph changes**. Stock age is shown on every flag; status is `unknown` when the feed is stale. Same pattern for scheduling and the FHIR reader. Architect tier exposes scheduling + stock as an MCP server.

## 12. Non-functional design

- **Peak:** 1,400 req/h; 9,000 appts/day. Stateless API containers, autoscale on CPU and request volume.
- **Async:** PDF extraction, chunking, embedding, STT run on queue workers with job id + status endpoint; clients poll/subscribe.
- **Per-call:** trace id and spans, scrubber on egress, guardrails in/out, rate limiter, cost meter, timeout + capped exponential backoff + circuit breaker.
- **LLM down:** degrade to the human queue.
- **Routing:** small model classifies/extracts, large model drafts, fallback provider configured *and tested*.
- **Parallelism (Architect):** LangGraph `Send` API with bounded worker pool.
- **Caching:** slots 30 s, embeddings by content hash, prompt prefixes where supported.
- **Rate limits:** token buckets per patient and per address; stricter bucket for booking writes.

## 13. Deployment (D6, ADR pending)

Deck's opening scores: On-prem (strong residency/audit, weak ops/time-to-value) · Private cloud India region (balanced) · Public cloud + public LLM (weak residency) · **Hybrid** (identified data in-region, de-identified LLM calls, two estates to run). The brief's constraints point to **hybrid**; the team must rescore with Gate-2 answers and name the trigger that flips it (e.g., de-identified SOAP quality degrades → on-prem local model). Record as ADR.

## 14. Threat model (D7) and assumptions register (D3)

| Flow | Threat (STRIDE) | Control | Proof |
|---|---|---|---|
| Ask my record | Hidden PDF instructions read another patient's chunks (Info disclosure) | SQL patient filter; foreign-doc-id output scan | Red-team PDF fails if filter removed |
| Find my doctor | Scripted bookings hoard slots (DoS) | Rate limit, OTP at booking, idempotency | 1,000 bookings → 20 |
| Scribe | Note edited after signature (Tampering) | Signed notes immutable; edit = new version with hash in audit | Update attempt rejected + audit row |
| Egress | Identified text in vendor logs (Info disclosure) | Scrubber, on-prem token map, zero-retention | 200 payloads, 0 hits |
| Data at rest | DB dump leaves (Info disclosure) | Encryption, least privilege, no shared admin | Access review |

D7 adds one row per remaining STRIDE class (Spoofing, Repudiation, Elevation of privilege).

| Assumption | Validation | Fallback |
|---|---|---|
| FHIR demographics read ≤ 300 ms | 50 timed calls on sandbox/mock | Cache per session; manual lookup |
| Nightly stock CSV ready before clinics open | A week of file timestamps | Stock age on flags; unknown if stale |
| Intake in English or mixed Hindi-English | 200 synthetic intakes | Language-detect node before match |
| Doctor reviews during the consult | 5 role-played consults | End-of-session batch queue |
| One slot = one appointment | Ask front desk about overbooking | Capacity-based slots |
| De-identified text suffices for SOAP | 30 transcripts with/without identifiers | Local on-prem model |

Pre-mortem (filed day 5, reread day 12): cross-patient chunk · invented medicine · missed red flag · double-booking · cost runaway · ignored drafts.

## 15. Corrections and conflicts found while merging

| # | Where | Issue | Handling here |
|---|---|---|---|
| 1 | docx §2.2 vs deck p.33 | docx integrates ABHA validation as core; deck calls ABHA linking an Architect-tier extension | Treated as extension; OIDC + OTP is Core |
| 2 | docx §4.1 | Consent has a stored `Dynamic_Status` that duplicates `expiry` and can go stale | Enforce on `expires_at`; status derived or view |
| 3 | docx consent table | Lacks `purpose`; deck access matrix says consent carries purpose | Added `purpose` |
| 4 | deck p.19 | "1,400-doctor split" but the generated directory has 500 doctors (and 500 × 16 × 60 = 480k) | Use 500; flag to faculty |
| 5 | deck p.19 | "38 specialties" vs "forty uneven specialty labels" | 38 target; map ~40 labels down |
| 6 | docx vs deck | docx omits Redis, 30-day checkpoint retention, audit 1-year, p95 targets, threat model | Added from deck |
| 7 | docx §1.2 | English-first release, yet assumptions expect mixed Hindi-English | Language-detect node; English output only for v1 |
| 8 | deck footer | "FHIR is optional" on some pages | Mock FHIR acceptable; keep interface |
| 9 | docx §3.2 | "Ambient audio" vs deck's "dictation" | Treat as audio upload from doctor console; confirm in D2 Q6 |
| 10 | docx | Says 1,400 req/h is a "booking engine" rating; deck says all requests | Load test all endpoints at 1,400/h |

## 16. Repository layout (target, from deck p.48)

```
docs/        PRD.md ARCHITECTURE.md RULES.md DESIGN.md TASKS.md MEMORY.md
             adr/ diagrams/ assumptions.md data-contracts/ task-cards.md
data/        inventory.md transforms/ (+tests) synthetic/prompts/
services/    agent/ scheduling/ records/ scribe/
evals/       sets/ runs/ report.md
infra/       docker-compose.yml deployment-adr.md
memo/        executive-memo.md
AI-COLLABORATION.md
```

Only `docs/` is created so far. The rest is scaffolded as tasks in [TASKS.md](TASKS.md).
