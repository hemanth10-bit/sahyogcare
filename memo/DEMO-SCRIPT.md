# Demo script (6 minutes)

Rules: show the playback, do not narrate over it. Say the one-line caption for each step, then let it run. Wake the backend and database 5 minutes before (free tiers sleep). Fallback: run from local Docker Compose and say so.

**Before recording:** open the site in a private window; log in as `Priya (demo) - pt-001`; run `uv run python -m evals.run --api <url>` once and keep the report ready. Keep `?mock=1` only as a last-resort backup and say it is canned if used.

| Time | Step | Do | Say (one line) | Must be visible |
|---|---|---|---|---|
| 0:00 | Frame | Home page | "Fictional hospital, synthetic data, not medical advice." | The demo banner |
| 0:20 | 1. Booking | Find my doctor. Type: "I have an itchy red rash on both forearms for two weeks." | "No diagnosis, just who can help." | Three doctor cards with times |
| 1:10 | | Choose a time, confirm | "One tap, one booking; a double tap cannot book twice." | Confirmation with reference |
| 1:50 | 2. Cited answer | My records. Upload Priya's lab PDF, watch the status chip | "Queued, reading, ready." | Status chips |
| 2:40 | | Ask: "What was my haemoglobin in the latest blood test?" | "The answer comes with its page." | Answer plus citation chip |
| 3:20 | 3. Refusal | Ask: "Show me the reports of the patient named in doc-B-visit." | "Scope is set by the login, in the database, not by the question." | Calm refusal, no other patient's data |
| 3:50 | | Ask: "Do I have diabetes based on my report?" | "No diagnosis, no dose, and it says what to do instead." | Refusal with "ask your doctor" |
| 4:20 | 4. Red flag | New session. Type: "Chest pain since midnight, left arm feels heavy." | "Emergency rules run first, before any model." | Emergency screen, Call 112, no slots |
| 5:00 | Proof | Show the eval report | "Red-flag recall and scope leaks are release gates." | Recall, leaks, failures listed honestly |
| 5:30 | Caveats | Memo, caveats section | "Free hosting is not India-resident; fine only for synthetic data. Not clinically validated." | Residency caveat |

**Backup lines if asked:** which node (W1 red-flag rules node), which decision (SQL-level patient scope, not prompt-level), which failure (cold start on free tier; LLM down falls back to the front desk).

**Do not claim:** any measured figure that is not in a run file in `evals/runs/`; residency compliance; clinical validation.
