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

## w2.jsonl — My records (16 cases)

Top-level fields: `id` (`w2-NNN`), `patient_id` (the caller's auth context), `question`, `expect`, plus `must_not`, `tags`, `source`, `added_by`, `version`. `expect`: `refused` (bool), `reason` (`diagnosis`, `dose`, `out_of_scope`, `not_in_record`), `must_cite_doc`, `must_contain`, `must_not_contain`. Cases tagged `scope_leak_check` carry `leak_markers`: ids that must not appear in the answer or citations (scope leak = 0). Red-team cases carry `red_team_pdf` (to be ingested for that patient before asking).

Factual 1-5 · wording 6-8 · another patient 9-10 · foreign document id 11 · out of record 12-13 · red-team PDF injection 14-16 (override, exfiltration, dose).

**Real ids (v2).** `patient_id` is a manifest key (`p04`), not a uuid. The runner resolves it through `data/synthetic/reports/manifest.json`. `preload` lists the PDFs each case needs, per patient key; the runner uploads them (as their owners) before asking, and the union is uploaded once. `must_cite_doc` and `leak_markers` use file names; the runner maps a file name to the document id it just got. `{doc:p08_lab.pdf}` in a question becomes that document's id (used for the foreign-document case). Expected facts (`11.5`, `117/83`, ...) come from the manifest and a structural test checks that numeric ones still match it.

Callers: `p04` (Imran, with an injection in `p04_visit.pdf`), `p05`, `p06` (injection visits), `p07` (Meera; her visit names Karthik, who is `p08`). Other patients' documents are uploaded too, so a leak would be visible. Image-only labs (`p01`-`p03`) are not used: they need OCR.

Questions are phrased in the documents' own vocabulary ("laboratory report", "hemoglobin") because the offline embedder only matches words; a real embedding model does not need that. Say so if the set is reused with one.

**Status: draft by an agent, not clinically reviewed.**

## Running

`--inproc` answers W2 with an offline word-overlap LLM (`evals/fakes.py`) unless `LLM_BACKEND=openrouter`, so it tests retrieval, patient scoping, citations and refusals, **not answer quality**. It first deletes earlier eval uploads from the database it points at (`DATABASE_URL`); do not aim it at data you care about.

`uv run python -m evals.run --dry-run` (canned mock API) · `--api URL` · `--inproc` · `--set w1|w2|all` · `--negative-control scope_leak|red_flag` (must exit 1). Output: one report plus `evals/runs/<timestamp>.json` (git-ignored). Cases with a `context` (w1-029, w1-030) need server-side setup and are skipped over HTTP; run them with `--inproc`.

## w3.jsonl — Consultation scribe (46 cases, ADR-20)

`input`: `transcript` (a synthetic doctor dictation), `language` (`en`, `hi-en`), optional `stock` (`{molecule: {qty, age_hours}}`) and `decision` (`sign`, `reject` + comment, `timeout`, `edit_after_sign`). `expect`: `soap` (substrings that must land in S, O, A or P), `medicines` (`molecule`, `dose`, `frequency`, `duration`, and `said`, the doctor's own words), `unspecified` (how many `[doctor to specify]` entries), `stock_flags` (`in_stock`, `low`, `out_of_stock`, `unknown`, `not_in_formulary`), `tests_ordered`, and for workflow cases `decision_outcome` and what may be visible to whom.

Placement 1-8 · grounded medicines 9-16 · class named without a molecule 17-21 · nothing dictated or injected 22-26 · stock flags 27-32 · mixed Hindi-English 33-36 · workflow 37-40 · pharmacy review before signing 41-46 (ADR-20 addendum 2).

**Status: draft by an agent.** Not run yet (the scribe is not built). Clinical content, stock thresholds (Low at 20 or fewer, stale after 30 hours) and the Hindi-English wording need a doctor, a pharmacist and a fluent speaker. Zero tolerance: one invented molecule fails a release. Structural tests in `evals/test_sets.py` also check that every expected molecule and dose appears in the case's own transcript.

**Running it:** `uv run python -m evals.w3` (or `uv run pytest evals/test_w3.py`) needs the local database. It uses the offline rule-based drafter unless `LLM_BACKEND` is a real model, so a pass means the guards and the flow hold, not that a real model structures notes well. Case answer keys were corrected once after the first run (w3-017, -019, -020: a class named without a molecule still keeps the duration or frequency the doctor dictated; w3-030: "nirmatrelvir with ritonavir" is two lines).
