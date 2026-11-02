# ADR-17 Front desk queue and staff roles

Status: accepted (draft by agent; pending human review) · Date: 2026-11-02 · Implements PRD E2-3 (Meena): "a live queue of assistant bookings and escalations; can override any".

## Decision
- **Role from Supabase `app_metadata.role = 'front_desk'`**, set by an admin in the dashboard or with SQL. Never from `user_metadata`, which any signed-in user can write for themselves (a test proves a spoofed `user_metadata.role` is refused). Staff are not made through the sign-up form.
- **Staff accounts are not patients.** They get 403 on patient routes, and `/me` answers `{name, role}` without creating a patient row. Patients get 403 on `/desk`. The passwordless stub (ADR-08) has no roles, so `/desk` is 403 in stub mode.
- **`desk_ticket` table (migration 0009)**: one row per escalation, written by the W1 graph: `emergency` (red flag) and `front_desk` (two low-confidence turns). It stores the patient id, a **reason code** (rule ids or `low_confidence`), and a hash of the session id. It stores nothing a patient typed. Unique on (kind, session key), so a patient who keeps typing in a flagged session creates one ticket. Ticket creation never raises into the patient's reply (S1: the emergency message does not depend on the desk queue).
- **`/desk` routes** (`services/scheduling/desk_api.py`): `GET /queue`, `POST /tickets/{id}/resolve`, `POST /appointments/{id}/cancel`, `GET /appointments/{id}/alternatives`, `POST /appointments/{id}/reassign`. Writes need an `Idempotency-Key` header and are idempotent in effect (cancelling twice, resolving twice, moving to the slot it is already in).
- **Overrides keep the booking invariants:** cancel frees the slot; reassign moves only within the same specialty, only to a future slot, under a row lock with the same capacity count as booking, and the existing unique index stops a patient holding a slot twice.
- **What the desk sees:** name, phone, doctor, clinic, time, status, reason code. Never symptoms or records (matches the access matrix: "demographics"). It does not use the patient-scoped database role, because it reads across patients by design; its access control is the role check, applied on every route.
- **Audit (Kavita):** each queue load writes one `audit_event` row per patient shown (`actor = staff:<id>`, `role = front_desk`, purpose `desk_view_queue`), and each cancel, move, resolve and alternatives lookup writes a row.
- **Live:** the page polls every 10 s while the tab is visible. No push.

## Consequences
- A stolen staff token exposes the names and phone numbers in the queue. Before real use: MFA for staff, short sessions, an IP allowlist, and an audit viewer for compliance (not built).
- Patients are not told when the desk cancels or moves their booking (the SMS gateway is a mock). Not built: tickets assigned to a person, notes, response-time timers, pagination, moving across specialties, staff management screens.
- Staff must be given the role by an admin (see infra/DEPLOY.md). Until then the desk page says "This account is not front desk staff."

## Tests
`api/tests/test_front_desk.py` (role gate incl. spoofed metadata, stub mode refused, staff are not patients, queue contents and no clinical text, audit rows, cancel and capacity, reassign rules, ticket resolution), graph tests (one ticket per session, codes only, a failing queue never blocks the emergency reply), `web/tests/test_browser_desk.py` (including a patient's red flag reaching the desk in a second browser without what they typed).

## Addendum: hand-off cards and booking on the patient's behalf (2026-11-02)
**Gap found:** the patient page's "Talk to the front desk" button only displayed a reassuring message and created no ticket, and two other hand-off paths (no doctor free; a booking falling through to a hand-off) also told the patient help was coming without queueing anything. Only the assistant's own "two unclear answers" path made a card.
- **`POST /w1/handoff`** makes a card (reason `patient_requested`) and the page says help is coming only after it succeeds (an error is shown otherwise). `no_doctors` and the booking fall-through now queue cards too. One card per conversation (same session key the graph uses).
- **Booking from a card:** on a `front_desk` card, "Book an appointment" opens a dialog: pick a specialty (the card deliberately holds no symptoms, so a person chooses it, on the phone with the patient), then a doctor and a time. `POST /desk/tickets/{id}/book` books for the patient under the same capacity rules (row lock, count under it), closes the card, audits under the staff member, and derives the appointment's idempotency key from the ticket so two staff cannot book one request twice.
- **Emergency cards cannot be booked:** they need a call and dispatch.
- **Card titles** say why: asked for the desk, no doctor free, or the assistant could not choose.
- **Not built:** the patient portal has no "my appointments" view, and the confirmation message is a mock gateway, so the patient only learns the time from the desk's call. Staff cannot yet add a note to a card or reassign a card to a colleague.
