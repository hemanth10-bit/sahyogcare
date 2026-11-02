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
- `GET /desk/queue` tickets now carry `patient.phone` (or null) and, for `kind == "emergency"` only, `emergency_contact: {name, phone} | null`. The queue list never carries address or date of birth; they come only from the details route below.

- `GET /desk/patients/{patient_id}` (staff only) `-> {"patient_id", "name", "phone", "dob", "age", "address", "emergency_contact": {name, phone} | null}`: everything the patient entered about themselves, nothing from reports, symptoms or chat. Only for a patient in the queue (an open escalation, or a booking in the queue window); anyone else is 404. Each successful call writes an `audit_event` (`desk_view_patient_details`, record `patient:<id>`). Missing values are null.
