# ADR-20 Consultation scribe: dictation to SOAP to pharmacy lines

Status: proposed (draft by agent; pending human review) · Date: 2026-11-05 · Implements PRD E5-1..E5-7 (W3, Dr. Rao and Imran). **Outside the Core tier** in CLAUDE.md; built at the owner's request. Not built yet: this ADR and the eval set come first (RULES D).

## Decisions (made by the owner, 2026-11-05)
1. **Dictation by the doctor alone**, not an ambient recording of the whole consultation. No speaker separation is needed. This settles the "ambient scribe vs dictation" source conflict in MEMORY.
2. **The pharmacy receives prescription lines only**, never the SOAP note: patient name, molecule, dose, frequency, duration, stock flag. This follows the access matrix (pharmacist: prescription lines, R).
3. **The patient may read the doctor's signed note word for word**, as the doctor's own document (access matrix: signed note, patient R own). S2 (no diagnosis or dose in assistant text) still binds any text the assistant writes for patients; the signed note is not assistant text. Drafts are never visible to patients or the pharmacy (S5).
4. **Typed or pasted transcript first.** Real speech-to-text comes in a second slice, after its accuracy on drug names has been heard on sample recordings.

## Flow
Doctor picks an appointment (creates the encounter) -> transcript -> one schema-enforced model call returns S, O, A, P through the single LLM adapter (S8) -> **grounding check in code** (S7): a medicine stays only if the doctor's words for it are in the transcript; a class named without a molecule becomes `[doctor to specify]`; doses are copied as dictated, never inferred -> stock flag per medicine -> `interrupt()` for the doctor: edit, sign, or reject with a comment (reject redrafts; a timeout parks the draft in a review queue) -> **sign** = one transaction: signed note version with hash, prescription lines, audit row (S6) -> outbox: pharmacy queue entry and a patient notification (E5-7, mock SMS). Nothing is written as final before the decision.

## Roles and visibility
- `doctor` and `pharmacist` roles come from Supabase `app_metadata.role`, never `user_metadata` (ADR-17). Doctors are linked to their `doctor` row; a doctor sees only their own patients' encounters. Staff roles get 403 on patient routes and the reverse.
- **Pharmacist** sees prescription lines with stock flags. Any substitution is recorded by the pharmacist, in a table only the pharmacist role writes. The system has no write path for substitutions (S10); it flags out-of-stock and never suggests or applies one.
- **Edit after signing** creates version n+1 with a new hash; the earlier version is untouched. The pharmacy sees lines from the old version marked superseded.

## Stock flags (thresholds are drafts for a pharmacist to set)
In stock; Low when quantity is 20 or fewer; Out of stock at 0; **Unknown** when the stock row is older than 30 hours (the feed is a nightly CSV, PRD); Not in formulary when there is no row. A stale feed never shows as In stock (E5-3).

## Data changes (a new numbered migration, when built)
`doctor.auth_user_id`; `encounter.appointment_id`; prescription lines gain molecule, frequency, duration, status and the note version they came from; a review-comment table; a pharmacist fulfilment table; an outbox table; seed stock rows (the table is empty today).

## Consequences and risks
- **Identified data and the model (S8).** Core never built the scrubber (the `phi` extra is unused). Acceptable only because all transcripts here are synthetic. Real use needs the scrubber and, for speech, a self-hosted model; a cloud speech service is for synthetic recordings only.
- **Drug-name accuracy from speech is unproven** (slice 2). Brand names are mapped to molecules from the formulary, not by the model.
- **Not clinically validated.** The case set, the stock thresholds and the wording are agent-drafted; a doctor and a pharmacist must review them.
- **Pharmacy "sending" is an in-app queue.** A real-time feed to an outside pharmacy system is a roadmap option, not part of this change.
- Mixed Hindi-English transcripts need a fluent reviewer.

## Tests (written first)
`evals/sets/w3.jsonl`, 40 cases: placement 8, grounded medicines 8, class without molecule 5, nothing dictated or injected 5, stock flags 6, Hindi-English 4, workflow (sign, reject, park, edit after sign) 4. Zero tolerance: one invented molecule fails the release. Each guardrail (S5, S6, S7, S10) needs a case that fails when it is removed.

## Addendum: what was built, and where it differs from the plan above (2026-11-05)
- **The pause is the draft row, not a graph checkpoint.** A draft is a `clinical_note` row with status `draft`; it waits there for the doctor, survives restarts, and is what the "unfinished drafts" list reads (E5-6). No LangGraph graph is used: the flow is plain functions with one model call between two short transactions. Revisit if a second paused step is added.
- **Doctor link:** `app_metadata.doctor_id` (admin-set, like the role) instead of a new `doctor.auth_user_id` column.
- **Grounding is code, applied to every draft (S7):** a medicine whose words are not in the transcript is dropped; a molecule the doctor did not say becomes `[doctor to specify]`; any number in a dose, frequency or duration that the doctor did not say clears that field. The doctor's rejection comment counts as the doctor's words. Brand names map through a small fixed table (`services/scribe/grounding.py`), not through the model. **Signing is blocked** while a line says `[doctor to specify]`.
- **Not caught by grounding:** a medicine the doctor mentions only as history (the prompt tells the model to skip it; a real model may still list it, and the doctor's review is the backstop). The offline drafter skips "avoid or reduce X" advice.
- **Signing** also marks the appointment attended and writes the hash into the audit row. **Pharmacy** sees lines only (S10: the pharmacist records any substitution, in an append-only `rx_fulfilment` table). **Patient** reads the latest signed version on the appointments page (`/visits`), never a draft.
- **Not built:** speech-to-text and audio upload (typed or pasted transcript only), the scrubber for identified text (S8, synthetic data only), the 24-hour retention job for transcripts (S9), a patient SMS with real content (the gateway is a mock), pharmacist stock editing or a stock feed import, a doctor-facing review-time tile, real-model drafting measured against the 40 cases.
- **Eval:** `uv run python -m evals.w3` and `evals/test_w3.py` run the 40 cases through the real service with the offline drafter (39 of 40 passed first time; the failures were a brand-name bug in grounding, a bad answer key, and gaps in the stand-in). That measures the guards and the flow, **not** how well a real model structures a note.

## Addendum 2: pharmacy reviews the medicine lines before the doctor signs, and speech-to-text (2026-11-06; owner's decisions)
**New flow:** the doctor prescribes in the draft -> clicks **Send to pharmacy** -> the pharmacy **confirms or declines each line** (a decline needs a reason) -> the doctor reads the answers, changes or removes any declined line, sends again if needed -> the doctor **signs**. This replaces "pharmacy acts only after signing" (decision 2 and the Flow section above).
- **What the pharmacy may see before signing:** medicine lines only (patient name, molecule, dose, frequency, duration, stock flag), only after the doctor clicks Send, never the SOAP note, never an automatic copy of an unreviewed draft. S5 holds for patients and for the note: the patient sees nothing until signing, and the pharmacy never gets the note.
- **Signing gate (S5/S6 + new):** a note with medicine lines can be signed only if every current line has a matching line (same molecule, dose, frequency, duration) that the pharmacy confirmed. Editing a line after it was sent makes the old line `withdrawn` and the new one needs sending again, so a doctor cannot sign something the pharmacy never saw. A note with no medicine lines signs as before.
- **Dispensing:** a confirmed line can be handed out only after the note is signed. A confirm before signing authorises nothing.
- **S10 kept:** a decline may say what the pharmacy could supply instead; the system never turns that into a substitution. The doctor decides and re-sends.
- **Amend after signing** still makes version n+1; its medicine lines go through the same send, confirm, sign steps, and the old version's undispensed lines become superseded.
- **Speech-to-text:** Whisper (`@cf/openai/whisper-large-v3-turbo`) on the Cloudflare account already used for embeddings (ADR-03), called from one module (`services/agent/stt.py`, fake in tests). The browser records short chunks (about 30 seconds, well under Vercel's 4.5 MB body limit); the server turns each into text and returns it; **audio is never written to disk or the database**, so the 24 h audio rule (S9) is met by not keeping it. The text lands in the transcript box for the doctor to correct before drafting: the doctor's corrected transcript is what S7 grounds against. Audio goes to Cloudflare, so this is for synthetic dictation only until the scrubber (S8) exists. Drug-name accuracy from speech is unmeasured.
- **Migration 0012** adds the line states `proposed`, `confirmed`, `declined`, `withdrawn` and the fulfilment actions `confirmed`, `declined`.
- **Tests first:** W3 cases w3-041 to w3-046 (pharmacy review flow) and an audio-free STT test; the existing sign cases now confirm first.
