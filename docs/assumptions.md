# D3 Assumptions register

Status: **draft**. Rows 1–6 are from ARCHITECTURE §14; 7–10 are added from DECISIONS and the source conflicts. Owners are roles, not named people (team not yet assigned; MEMORY → Open questions). Status values: open · validated · broken.

| # | Assumption | Owner | Validation | Fallback | Status |
|---|---|---|---|---|---|
| 1 | FHIR demographics read ≤ 300 ms | Platform lead | 50 timed calls on sandbox/mock | Cache per session; manual lookup | open |
| 2 | Nightly stock CSV ready before clinics open | Pharmacy liaison | A week of file timestamps | Stock age on flags; unknown if stale | open |
| 3 | Intake in English or mixed Hindi-English | W1 lead | 200 synthetic intakes | Language-detect node before match | open |
| 4 | Doctor reviews during the consult | W3 lead | 5 role-played consults | End-of-session batch queue | open |
| 5 | One slot = one appointment | W1 lead | Ask front desk about overbooking (D2-Q5) | Capacity-based slots | open |
| 6 | De-identified text suffices for SOAP | W3 lead | 30 transcripts with/without identifiers | Local on-prem model | open |
| 7 | Free-tier DB (500 MB) holds ~500 PDFs, ~15k chunks, slots, checkpoints and jobs | Platform lead | Measure size after each load (TASKS 7b) | Trim slot window; purge checkpoints; fewer PDFs | open |
| 8 | Cloudflare `bge-m3` returns 1,024 dims and its daily allowance covers ~15k chunks | Data lead | One test call; count neurons used by a batch | Batch over several days; smaller corpus | open |
| 9 | Render free (RAM unstated) runs LangGraph + PDF libs + Tesseract | Platform lead | Hello-world deploy, then the real image | Run the demo from local Docker Compose | open |
| 10 | Draft red-flag rule list covers the common emergencies in English and Hindi-English | Safety owner | Eval set `w1-017` and siblings; recall 100% | LLM escalate-only pass; add rules; **needs medical review** | open |
| 11 | 1,400 req/h means all traffic, not only bookings | Platform lead | Ask client (source conflict 10) | Load-test all endpoints at that rate | open |
| 12 | Kaggle source counts and licences match the deck (e.g. No-Shows 110,527) | Data lead | Row counts and licence check at load | Report measured counts; drop the source | open |

Open: owner roles need real names once pods are formed.
