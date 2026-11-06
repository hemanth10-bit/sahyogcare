# API contract (Lane 1 owns; other lanes code against this)

Base: `/api` on Vercel (rewritten to `api/index.py`), root locally. JSON unless stated. All times ISO 8601 UTC.

## Conventions
- Auth: `Authorization: Bearer <token>`: a Supabase Auth access token when `auth_mode` is `supabase` (deployed, ADR-16), or the stub token from `/auth/login` locally (ADR-08). Required on every `/w1/*` and `/w2/*` route. The patient id comes only from the token claims (S3); routers receive the dependency `get_patient_id` and never read an id from body or query.
- Trace id: every response carries `X-Trace-Id`; send your own `X-Trace-Id` to propagate.
- Idempotency: every write takes a client-generated key, in the `Idempotency-Key` header or an `idempotency_key` body field. Same key + same route returns the stored response; the DB unique columns (`appointment.idempotency_key`) remain the last line of defence.
- Errors: `{"error": {"code": str, "message": str, "trace_id": str}}`. Codes: `unauthorized` 401, `forbidden` 403, `not_found` 404, `invalid_request` 422, `conflict` 409, `rate_limited` 429, `internal` 500.

## Endpoints

### GET /health
`-> {"status": "ok", "db": bool}` (no auth).

### GET /config
`-> {"auth_mode": "stub"|"supabase", "supabase_url"?: str, "supabase_key"?: str}` (no auth). The browser uses it to pick the login form. The URL and publishable key are public by design.

### GET /me
`-> {"name": str}` for the signed-in patient.

### POST /auth/login (stub mode only)
`{"patient_id": uuid} -> {"token": str}`. Stub OTP (ADR-08): no code is checked. Token is HMAC-signed, 1 h expiry, claims `{sub: patient_id, exp}`.

### POST /w1/triage
`{"session_id": str, "text": str} -> {"status": "red_flag"|"clarify"|"shortlist", "message": str, "specialty"?: str, "options"?: [{"doctor_id","name","specialty","clinic","slot_id","start"}]}`
Red-flag rules run before any model step (S1). `red_flag` has no options. Patient-facing text has no diagnosis or dose (S2).

### POST /w1/choose
`{"session_id": str, "slot_id": uuid, "idempotency_key": str} -> {"status": "booked", "booking_id": uuid, "doctor": {...}, "start": iso}`

### POST /w1/handoff
`{"session_id": str}` + `Idempotency-Key` header `-> {"status": "queued"}`. The patient chose "talk to the front desk": puts a `front_desk` card (reason `patient_requested`) in the desk queue, one per conversation (a hand-off the assistant already queued is not queued twice). Returns an error, not "queued", if the card could not be created, so the page never promises help that was not requested. `POST /w1/triage` also queues a card (reason `no_doctors`) when no doctor is free for the specialty.

### POST /w2/documents
multipart `file` (PDF) `-> {"document_id": uuid, "status": "queued"|"processing"|"ready"|"failed"|"needs_ocr", "notice"?: str}`. `notice` is patient-facing: set when the same bytes were already uploaded by this patient (the existing document is returned, no new copy) or when the report's `Patient:` line names someone other than the signed-in patient (warn, never block; the owner is always the login). OCR runs only locally/in compose (ADR-15); on Vercel the upload is stored and queued.

### GET /w2/documents/{id}
`-> {"status": ...}` Only the owner's documents; otherwise `not_found`.

### POST /w2/ask
`{"question": str} -> {"answer": str (never contains chunk or document ids; they are scrubbed and appear only in `citations`), "citations": [{"document_id","chunk_id","page","snippet"}], "refused": bool, "reason"?: str}`
Scope is applied in SQL via `patient_scoped_conn` (S3). Citations must be inside the retrieved set (S4).

## Lane integration
- `services.scheduling.api.build_router(get_patient_id) -> APIRouter` mounted at `/w1`.
- `services.records.api.build_router(get_patient_id) -> APIRouter` mounted at `/w2`.
- DB: `from services.agent.db import patient_scoped_conn, conn`. LLM: `get_llm_client()`. Embeddings: `get_embedder()`.
- Idempotency helper: `from api.idempotency import idempotent` (see module docstring).


## Front desk (staff only, ADR-17)
All routes need a Supabase token whose `app_metadata.role` is `front_desk`: 401 without a token, 403 otherwise (also 403 in stub mode). Writes need an `Idempotency-Key` header (400 `idempotency_key_required` without it).

- `GET /desk/queue -> {"tickets": [{ticket_id, kind: "emergency"|"front_desk", reason, created_at, patient: {patient_id, name, phone}}], "bookings": [{appt_id, status, created_at, starts_at, doctor, specialty, clinic, patient: {...}}]}`. Open tickets only, emergencies first; bookings from 1 day ago onward. No symptoms, no record content.
- `POST /desk/tickets/{id}/resolve -> {"status": "resolved"}` (404 unknown id; repeating is a no-op).
- `POST /desk/appointments/{id}/cancel -> {"status": "cancelled"}` (409 unless booked; repeating is a no-op).
- `GET /desk/appointments/{id}/alternatives -> {"slots": [{slot_id, doctor, clinic, starts_at}]}` up to 10 free future slots, same specialty.
- `POST /desk/appointments/{id}/reassign {"slot_id": uuid} -> {"status": "moved"}` (409: different specialty, past, full, or the patient already holds it).
`GET /me` returns `{"name", "role": "patient"|"front_desk", "profile_complete"?: bool}` (the last for patients); patient routes answer 403 to a staff token.


## Patient profile (patient token only; staff get 403; ADR-19)
- `GET /profile -> {"name", "phone", "dob": "YYYY-MM-DD"|null, "address", "emergency_contact_name", "emergency_contact_phone", "complete": bool}`.
- `PUT /profile {"phone"?, "dob"?, "address"?, "emergency_contact_name"?, "emergency_contact_phone"?}` replaces all five fields (blank or missing clears one). Needs `Idempotency-Key`. Phones are stored as E.164 (`+919876543210`). 422 with a plain message for a bad number, an impossible date, an address over 300 characters, or an emergency contact with only a name or only a number.
- Sign-up sends `phone` in the Supabase user metadata; it only seeds the patient row.

## My appointments (patient token only; staff get 403)
- `GET /appointments -> {"upcoming": [A], "past": [A]}` where `A = {"status": "booked"|"cancelled"|"attended"|"no_show", "start": ISO, "doctor", "specialty", "clinic"}`. Scope is the token's patient id, applied in SQL. `upcoming` = still booked and not yet started (soonest first); `past` = everything else, newest first, at most 20. No ids or keys are returned. Read-only: cancelling or moving is done by the front desk.
- `GET /desk/queue` tickets now carry `patient.phone` (or null) and, for `kind == "emergency"` only, `emergency_contact: {name, phone} | null`. The queue list never carries address or date of birth; they come only from the details route below.

- `GET /desk/patients/{patient_id}` (staff only) `-> {"patient_id", "name", "phone", "dob", "age", "address", "emergency_contact": {name, phone} | null}`: everything the patient entered about themselves, nothing from reports, symptoms or chat. Only for a patient in the queue (an open escalation, or a booking in the queue window); anyone else is 404. Each successful call writes an `audit_event` (`desk_view_patient_details`, record `patient:<id>`). Missing values are null.

- `GET /desk/specialties -> {"specialties": [name, ...]}` (staff).
- `GET /desk/tickets/{id}/availability?specialty=<name> -> {"doctors": [{doctor_id, name, languages, clinic, slots: [{slot_id, starts_at}]}]}`: up to 8 doctors (soonest free first), up to 6 free future slots each; leaves out full slots and ones the patient already holds. Only for an open `front_desk` request (409 for emergencies and handled requests; 404 for an unknown specialty).
- `POST /desk/tickets/{id}/book {"slot_id"}` + `Idempotency-Key -> {"status": "booked", "appt_id", "doctor", "starts_at"}`: books the slot for the patient behind the request, closes the request, audits `desk_book_for_patient`, sends the usual confirmation message (a mock today). One booking per request; repeating returns it; a different slot afterwards is 409 ("use Move on the booking"). 409 too for a full or past slot or one the patient already holds; emergencies cannot be booked this way.

## Scribe (ADR-20). Doctor: `/scribe`; pharmacist: `/pharmacy`; patient: `/visits`
Roles come from Supabase `app_metadata`; each router refuses the others (403). Every POST needs `Idempotency-Key`. A doctor account also needs `app_metadata.doctor_id`.
- `GET /scribe/day -> {"appointments": [{appt_id, start, patient, clinic, encounter_id|null, note_status: null|"draft"|"signed"}]}` (the doctor's own bookings).
- `GET /scribe/drafts -> {"drafts": [{encounter_id, patient, updated_at, parked}]}`: unsigned drafts; `parked` = untouched for 10 minutes.
- `POST /scribe/encounters {"appt_id"} -> {"encounter_id"}` (one per appointment; someone else's appointment is a 404).
- `GET /scribe/encounters/{id}` and the results of the writes below return a view: `{encounter_id, patient, start, has_transcript, note: null | {note_id, version, status: "draft"|"signed", signed_at, redraft_count, comments, soap: {S, O, A, P: [str], tests_ordered: [str], warnings: [str], medicines: [{said, molecule|null, dose, frequency, duration, status: "ok"|"unspecified", display, stock: {flag, qty, as_of}|null, pharmacy: {state: "not_sent"|"waiting"|"confirmed"|"declined", reason|null}}]}, ready_to_sign: bool}}`. `ready_to_sign` is true when every current line has a matching line the pharmacy confirmed (or there are no lines). `stock.flag` is `in_stock | low | out_of_stock | unknown | not_in_formulary`.
- `POST /scribe/encounters/{id}/transcript {"text"}` makes (or replaces) the draft. 409 if the note is already signed.
- `POST /scribe/notes/{id}/edit {S?, O?, A?, P?, tests_ordered?, medicines?}` (draft only; a doctor's edits are not re-grounded). `POST .../reject {"comment"}` redrafts from the stored transcript plus the comment. `POST .../send-to-pharmacy` (ADR-20 addendum 2: puts the current medicine lines, lines only, in the pharmacy queue; 409 with no lines, a `[doctor to specify]` line, or a signed note; a line changed since an earlier send is withdrawn and re-proposed). `POST .../sign` (409 while any line is `[doctor to specify]`, not sent, waiting, or declined, with the reason; a retry returns the signed view). `POST /scribe/encounters/{id}/amend` makes draft version n+1 from the signed note.
- `POST /scribe/transcribe` (doctor; raw audio body, no Idempotency-Key, at most 3,000,000 bytes) `-> {"text"}`. Speech to text through `services/agent/stt.py` (Cloudflare Whisper, or a fixed fake when `STT_BACKEND=fake`). The audio is not stored and the text is not logged. 422 empty, 413 too large, 502 `stt_unavailable` ("Type or paste the transcript").
- `GET /pharmacy/queue -> {"lines": [{rx_id, status: "proposed"|"confirmed"|"superseded", stage: "review"|"dispense"|"superseded", patient, molecule, said, dose, frequency, duration, doctor, clinic, sent_at, signed_at|null, stock}]}`: prescription lines only. `review` = sent from a draft, answer it; `dispense` = confirmed and the note is signed. `POST /pharmacy/lines/{rx_id}/confirm` and `/decline {"detail"}` (a reason is required; 422 without it) work on `review` lines. `/dispense | /unavailable` and `/substitute {"detail"}` (the pharmacist says what they gave; 422 without it) work on `dispense` lines only (409 "The doctor has not signed yet" otherwise). 409 if the line was already handled, withdrawn by the doctor, or replaced.
- `GET /visits -> {"visits": [{signed_at, doctor, specialty, version, note: {S,O,A,P}, tests_ordered, medicines: [{molecule, dose, frequency, duration, status}]}]}` for the signed-in patient: signed notes only, latest version per visit.
