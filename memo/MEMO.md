# Sahyog Care Companion: executive memo (DRAFT)

*Fictional client, people and figures. Every number below is either measured (with the run file named) or marked `TODO-MEASURE`. Nothing is estimated.*

## Business result

Patients book the right doctor without a phone call, and read their own reports in plain words with a source on every answer, while two safety gates hold: **no missed emergency** and **no record shown to the wrong person**.

| Measure | Target (PRD section 7) | Measured |
|---|---|---|
| Bookings completed without a call | >= 70% of synthetic sessions | TODO-MEASURE |
| Median time to book | < 3 min | TODO-MEASURE |
| Red-flag recall on eval set | 100% | TODO-MEASURE (run `evals.run` against the deployed API; the dry run only proves the runner) |
| Specialty accuracy | >= 85% | TODO-MEASURE |
| Scope leaks (red-team set) | 0 | TODO-MEASURE |
| Answer faithfulness | >= 0.9 | TODO-MEASURE (needs calibrated judge) |
| p95 triage / record answer | < 4 s / < 8 s | TODO-MEASURE (warm and cold, free-tier hosting) |
| Cost per consultation | formula + price-list date | TODO-MEASURE |

A target we miss is reported with the number reached and the reason, not dropped.

## What we built

- **Find my doctor (W1).** Rules check for emergencies before any model or booking step; emergencies get fixed wording and a 112 prompt, never slots. Otherwise one clarifying question at most, then three doctors with free times, and a booking that cannot double-submit.
- **My records (W2).** Upload a PDF, ask a question, get an answer limited to that patient's own documents, with citations. Questions about another person, about things not in the record, or asking for a diagnosis or a dose get a calm refusal.

## How we know it works

Golden sets: 30 W1 cases and 16 W2 cases (including 3 hostile PDFs that try to hijack the assistant). One command scores both and exits non-zero if red-flag recall drops below 100% or any scope leak appears. Negative controls show the gates fail when a leak or a missed red flag is injected.

## Caveats the reader must know

1. **Residency.** The free hosting tiers used for this demo (Vercel, Supabase free) are not shown to be India-resident, so the data-residency mandate cannot be claimed. This is acceptable only because all data is public or synthetic. A production release needs in-region hosting.
2. **Not clinically validated.** Red-flag lists, specialty labels and Hindi-English wording were drafted by an agent and have not been reviewed by a clinician or a fluent speaker.
3. **Free-tier behaviour.** Backends sleep when idle and the database pauses after a week; the first request can be slow. Latencies are reported warm and cold.
4. **Out of scope for Core.** Doctor scribe, pharmacy stock and the ABHA link are not built.

## Decision requested

Approve clinician review of the red-flag rules and specialty crosswalk, and an in-region hosting choice, before any pilot with real patients.
