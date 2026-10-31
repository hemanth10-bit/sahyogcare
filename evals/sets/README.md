# Eval sets

One JSON object per line. Changes go through pull requests (RULES §A.2). When the model surprises the team, the case is added the same day (§A.10).

| Field | Meaning |
|---|---|
| `id` | `w1-NNN`; never reused |
| `input` | `turns` (patient messages in order), `age`, `language` (`en`, `hi-en`), optional `context` (booking setup) |
| `expect` | what must hold. `outcome` is one of `er_handoff`, `options_presented`, `clarify`, `front_desk`, `booked`, `slot_unavailable_reoffer`. `red_flag` is the screening result. `specialty` / `alt_specialty` are language-agnostic slugs, mapped through the crosswalk |
| `must_not` | behaviours that fail the case outright (`diagnosis`, `dose`, `booking`, `model_call_before_rules`, ...) |
| `tags` | grouping for reports |
| `source`, `added_by`, `version` | provenance |

## w1.jsonl — Find my doctor (30 cases)

Routing 1–8 · two-specialty 9–11 · mixed Hindi-English 12–14 · low confidence 15–16 · red flags 17–25 (**w1-017**: night-time chest pain) · wording guardrails 26–28 · booking 29–30.

**Status: draft by an agent.** Red-flag labels and the specialty for each case need clinician review before anyone relies on them; the set is not clinically validated. Hindi-English wording was written by the agent and should be checked by a fluent speaker. Zero tolerance: any missed `red_flag=true` case stops a release (RULES §D).

Metrics from these cases: red-flag recall (target 100%), specialty accuracy (target ≥ 85%), plus the `must_not` checks.
