# D1 Automation ladder — task cards

Each task gets a rung and four answers (ARCHITECTURE §5). Rung 4 whenever a wrong answer costs patient harm or law, whatever the model can do. Status: **draft, from the architecture proposal; validate with the client (D2)**.

Note: ARCHITECTURE §5 lists 13 tasks, the deck says 12. Counted here as 13; see MEMORY → Source conflicts.

Questions: **Rule** known and stable? · **Input** bounded? · **Wrong** costs what, who notices? · **Sign-off** before the effect is real?

## Client tasks

| # | Task | Rung | Rule | Input | Wrong answer: cost / who notices | Sign-off | Workflow |
|---|---|---|---|---|---|---|---|
| 1 | Slot still free | 1 | Yes | Slot id | Double booking; patient at the desk | None (DB unique constraint) | W1 |
| 2 | Send confirmation | 1 | Yes | Booking | Missed visit; patient | None | W1 |
| 3 | PDF to text | 1 | Yes (OCR fallback) | PDF | Garbled record; surfaces in answers | None; ingest status shown | W2 |
| 4 | Medicine in stock | 1 | Yes | Molecule + clinic | Wrong stock flag; pharmacist | None; stock age shown | W3 (Pro) |
| 5 | Symptoms → specialty | 2 | Partly (crosswalk) | Free text, mixed language | Misrouted visit; front desk / patient | Patient picks from options | W1 |
| 6 | Report Q&A | 2 | No | Patient's own chunks only | Scope leak or invented fact; patient / audit | Post-check on cited doc ids | W2 |
| 7 | Dictation → SOAP | 2 | No | Transcript | Invented content in a note; doctor | Doctor signs | W3 (Pro) |
| 8 | "Needs a doctor?" | 2 | Partly | Free text | Patient harm if under-called | Rules first, LLM escalate-only | W1/W2 |
| 9 | Red-flag screen | 2 | Yes for known list; LLM only escalates | Free text | Missed emergency; patient harm | Recall 100% gate; ER handoff | W1 |
| 10 | Patient wording guardrail | 2 | Yes (no diagnosis, no dose) | Outgoing text | Diagnosis or dose to patient; legal | Deterministic post-check | W1/W2 |
| 11 | Choose among doctors/slots across facilities | 3 | No | Bounded tool results | Poor fit; patient | Patient chooses via `interrupt()` | W1 |
| 12 | Sign clinical note | 4 | No | Draft | Wrong record; patient harm, legal | Named doctor | W3 (Pro) |
| 13 | Pick substitute medicine | 4 | No | Candidates | Wrong drug; patient harm | Pharmacist (S10) | W3 (Pro) |

## Found in discovery (need ≥ 6; proposed, unconfirmed)

| # | Task | Rung | Rule | Input | Wrong answer: cost / who notices | Sign-off | Source |
|---|---|---|---|---|---|---|---|
| 14 | Language detect (English / Hindi-English) | 1–2 | Yes (detector) | Intake text | Bad match on Hindi text; patient | None; falls to clarify | Assumption 3 |
| 15 | Consent expiry check | 1 | Yes (`expires_at`) | Consent row | Unauthorised read; audit | None | ARCH §9 |
| 16 | Audit event on every record read | 1 | Yes | Request | Missing trail; incident owner | None | S3/S4 |
| 17 | Idempotent booking retry | 1 | Yes | Client key | Duplicate booking; front desk | None | RULES §C |
| 18 | Foreign-doc-id post-check | 1 | Yes | Answer + retrieved set | Cross-patient leak; patient | Block + open incident | S4 |
| 19 | PHI tagging of ingested chunks | 2 | Partly (Presidio) | Chunk text | Untagged PHI in egress; compliance | Egress scrubber test | ARCH §8 |
| 20 | Stock staleness flag | 1 | Yes (age threshold) | File timestamp | Stale stock shown as fresh; pharmacist | None; "unknown" when stale | Assumption 2 |

Open: tasks 14–20 are the author's inference. Confirm or replace after D2 answers.
