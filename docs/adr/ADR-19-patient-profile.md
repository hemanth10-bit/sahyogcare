# ADR-19 Patient profile and what the front desk may see

Status: accepted (draft by agent; pending human review) · Date: 2026-11-02 · Requested by the user: ask for a phone number at sign-up so the front desk can call; let patients complete a profile (emergency contact name and number, address, date of birth); show the number on the desk's emergency card.

## Decision
- **Stored on `patient`** (migration 0010): `phone` and `dob` already existed; added `address`, `emergency_contact_name`, `emergency_contact_phone`. Only the signed-in patient writes them (`GET/PUT /profile`, id from the verified token, S3). A PUT needs an `Idempotency-Key`, replaces all five fields and is naturally idempotent.
- **Sign-up asks for a mobile number.** It travels as Supabase `user_metadata.phone` and **only seeds** the patient row on first sign-in. `user_metadata` is writable by the user, so the API validates and normalises it again (E.164) and stores null if invalid; the profile page is where it is changed afterwards.
- **Validation is server-side and never echoes input.** Indian mobiles (10 digits, 0 + 10, 91 + 10, +91) or any number with `+` and a country code (8 to 15 digits). Date of birth: a real date between 1900-01-01 and today. Address <= 300 characters. The emergency contact needs a name and a number together, or neither.
- **Minimum necessary for the desk** (PRD access matrix: front desk = "demographics"): the **mobile number on every card** (a `tel:` link, or "No phone number on file"), and the **emergency contact on emergency cards only** ("No emergency contact on file" when absent). The desk never receives address or date of birth; the queue response does not contain them (tested). Every queue view is still audited per patient (ADR-17).
- **Nudge, not a gate:** `/me` returns `profile_complete`; patient pages show a one-line notice linking to the profile until all five fields are filled. Nothing is blocked by an incomplete profile.

## Consequences
- **This is personal data about real people** (and about a third party, the emergency contact), which the project rules otherwise avoid ("synthetic data only"). The sign-up and profile pages ask for made-up details in this demo. Before real use: a privacy notice and consent for the contact's details, phone verification (the number is not checked by an OTP, so it can be wrong or someone else's), per-field audit of profile reads, deletion and export, retention rules, and encryption at rest review.
- A patient can enter any number, including a wrong one; the desk calls whatever is on file.
- Existing accounts have no phone until they add one in the profile; their cards say "No phone number on file".

## Tests
`api/tests/test_profile.py` (16 phone cases; sign-up seed and bad seed; save and read back; clearing; 7 refusals; no echo of typed text; idempotency header; one patient never sees another's; staff get 403; desk phone and emergency-contact rules; address and date of birth never reach the desk; mutation-checked), `web/tests/test_browser_profile.py` (sign-up checks and stores the number, profile saves and persists, partial and bad input explained, nudge until complete, nav link, another account sees nothing, desk cards, and a full path from sign-up to an emergency visible to the desk).

## Addendum (same day, user request): on-demand patient details for the desk
The user asked for the desk's patient cards to be clickable and to give all the information the patient filled in, so help can be sent to the location in an emergency. **This supersedes the line above that the desk never receives address or date of birth.**
- `GET /desk/patients/{id}` returns name, phone, date of birth (and age), address and emergency contact. Nothing else: the query reads the `patient` row only, so no report, symptom or conversation text can appear (tested with planted report text; mutation-checked).
- **On demand, not in the list:** the queue list still carries no address or date of birth.
- **Only people in the queue** (open escalation, or a booking in the queue window); a resolved ticket closes access. Anyone else is 404, so staff cannot browse arbitrary patients.
- **Audited:** each open writes `desk_view_patient_details` under the staff member.
- **Patient-facing wording changed** on the profile page: it now says the front desk can see these details if they need urgent help.
- **No external link:** an "Open in maps" link was removed, because sending an address to a map service would break the PRD criterion that identified data never reaches an external API. The dialog has "Copy address" so staff can paste it into their own dispatch or map tool. Adding the link back is a one-line change if the trade-off is accepted.
- Still true: a stolen staff token exposes more than before (addresses of people in the queue); MFA and short staff sessions matter more now.
