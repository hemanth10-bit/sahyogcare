# DESIGN — Experience, content and interaction design

Status: Draft v0.1. The source material defines flows and behaviour but no visual identity. Visual items marked **Proposal** are mine, not the client's. Technical design is in [ARCHITECTURE](ARCHITECTURE.md).

## 1. Design principles

1. **Safety before convenience.** Emergencies interrupt everything.
2. **Humans stay in control.** Every AI output is a proposal until a person acts; humans can see, override, undo.
3. **Say less, cite more.** Short answers, always with a source.
4. **Honest about uncertainty.** Stale stock shows its age; low confidence asks, never guesses.
5. **Built for the language to change.** English now; layouts, strings and data must survive Hindi and Marathi.
6. **Serve the persona.** Each screen exists for one of the five personas in PRD §4.

## 2. Surfaces

| Surface | Primary user | Core job |
|---|---|---|
| Patient web/app | Priya | Triage → book → upload → ask |
| Doctor console | Dr. Rao | Pre-consult brief → dictate → review/sign |
| Front desk portal | Meena | Live queue, escalations, override bookings |
| Pharmacy desk terminal | Imran | See stock-flagged prescriptions; decide substitutions |
| Compliance/admin view | Kavita | Audit query, consent, deletion proofs, ops dashboard |

## 3. Key flows (screen-level)

### 3.1 Patient: Find my doctor (target < 3 min)
1. **Describe symptoms.** One free-text box, age, optional language. Prompt example text, no form maze.
2. **Emergency state** (if red flag): full-screen, high-contrast: "These symptoms need urgent attention now. Please call 112 or go to the nearest emergency department." Click-to-call 112; note that the emergency desk has been alerted and a nurse will call. No diagnosis named, no booking UI.
3. **One clarifying question** if confidence < 0.6; two low-confidence turns offer "Talk to front desk".
4. **Options.** Specialty (plus alternative, e.g., Physiotherapy) and three doctor cards: name, clinic, languages, next free slot. Pick a slot.
5. **Confirm.** Summary → confirm → SMS sent → confirmation screen with add-to-calendar and "change/cancel".

### 3.2 Patient: My records
- Upload PDF → status chip: *Queued → Reading → Indexed* (or *Failed, try again*). Visible within 60 s.
- Ask: chat-style input scoped to "My records" (label shows whose records, e.g., "Mum's records (access until 12 Dec)").
- Answer card: plain-language answer + citation chips (`Document · page`) opening the source page. Out-of-scope/diagnosis/dose requests show a calm refusal with "Ask your doctor" and a hand-off action.
- **Caregiver access:** grant sheet with who, what (Labs / Encounters), until when; expiry visible; revoke anytime.

### 3.3 Doctor: pre-consult brief → dictate → sign
- Pre-consult brief (demographics, recent encounters) before the visit.
- Dictation capture with clear recording state.
- **Review screen** (the 90-second screen): SOAP in four editable blocks; sentences quoting the doctor are visually distinct from structured fields; `[doctor to specify]` placeholders highlighted and block signing until resolved; medicines table with stock flag + stock age; Sign / Edit / Reject-with-comment. Timer is informational, not pressure.
- After sign: version number, "patient notified", edit history link.

### 3.4 Front desk
Live queue of assistant bookings and escalations (emergency tickets, low-confidence hand-offs): who, what, how long waiting, owner. One-click override/reassign slot. Never a dead end for patients.

### 3.5 Pharmacy
Prescription lines with stock flags: *In stock (n, as of …) / Low / Unknown (feed stale)*. Substitution is a human choice; the UI offers options, never auto-applies.

### 3.6 Operations/compliance dashboard
Tiles (target → measured): p95 triage, p95 record answer, red-flag recall, scope leaks, review time per note, cost per run, plus review queue. A tile with no data source is removed. Audit search: record → who/when/why.

## 4. Content and wording guidelines

- Plain language, reading level that works for a patient and a carer.
- Never name a condition as a diagnosis. Use scoped phrasing ("this may be handled by…", "your report says…").
- Always include a disclaimer pattern for medical content, enforced by the wording guardrail (not hand-typed per screen).
- Refusals are specific and kind: say what can't be done and what to do instead.
- Strings are keys, not literals; no concatenated sentences; allow text expansion for Hindi/Marathi; use locale-aware dates/numbers.
- Emergency copy is fixed and reviewed by the CMO persona; not model-generated.

## 5. States every screen must handle

Loading · empty · partial (OCR in progress) · error with retry · offline/slow (FHIR timeout → "front desk will confirm your details") · LLM down (→ human queue message) · expired consent · stale stock.

## 6. Accessibility and inclusion

Keyboard-operable, screen-reader labels, ≥ 4.5:1 contrast, no colour-only meaning (flags carry text/icons), large tap targets, works on low-end Android and spotty networks, voice entry optional for patients who find typing hard.

## 7. Visual language (Proposal)

The deck's diagrams use a pink/magenta/violet/gold palette with a glass surface; that is delivery-office styling, not client branding. Until the client supplies brand assets (the Sahyog logo is now in the header, see ADR-18; no wider brand guide yet):
- Neutral, calm clinical palette; one accent; reserved red only for emergencies.
- Semantic roles shared with diagrams: *code = neutral, model = accent, tool = secondary, human-wait = amber*.
- Tokens defined once (colour, type scale, spacing) and shared across surfaces; light + dark themes.

## 8. Design-to-engineering contracts

- Citation chip = `{doc_id, page}`; a chip with an id not in the retrieved set is a bug, not a UI case.
- Note status in the UI maps 1:1 to schema status (`draft` / `signed`); the patient app can never render a draft.
- Every state above has a corresponding API status/error code.
