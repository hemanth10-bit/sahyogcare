# ADR-21: Observability and tracing with Langfuse (metadata only)

Status: proposed (draft by agent; pending human review) · Date: 2026-11-06 · Implements the "Tracing" row in ARCHITECTURE and RULES (every model call has a trace id). Decisions by the owner: **Langfuse Cloud (free tier)** and **metadata only**.

## What gets traced
One trace per API request, keyed by the existing `X-Trace-Id` (Langfuse's 32-hex id is derived from it, so a support ticket's trace id finds the Langfuse trace). Inside it:
- `http.request` root span: method, route template, status code. Not the URL with ids, not headers, not bodies. Health checks are skipped.
- `llm.<Schema>` generation for every call through the single LLM adapter (S8): model, outcome (`ok` or the failure class when the fallback was returned), latency, token counts and cost when the provider reports them.
- `embed` (embedding) and `stt.transcribe` spans: counts and sizes (texts, audio bytes, characters out), outcome.
- Events for the guards, as counts and codes only: `w1.red_flag` (rule ids), `scribe.grounded` (lines kept, values dropped, lines needing the doctor), `scribe.sent_to_pharmacy`, `scribe.sign_blocked` (code), `pharmacy.answer` (action).

## What never goes in (S8, RULES "do not log identified data")
No prompt, model output, transcript, patient message, name, phone, note text, medicine free text, or pharmacy reason. This is enforced in one place: `tracing.clean()` keeps numbers, booleans and short tokens (up to 40 characters from `A-Za-z0-9_.:/-`, no spaces) and replaces anything else with `[withheld]`. Spans never set `input` or `output`. A test sends a prompt, a transcript and a model answer through the real code paths and fails if any word of them appears in anything exported. Langfuse Cloud is outside the project's boundary, so this holds even though today's data is synthetic: real data would need the same rule.

## Behaviour
- **Off by default.** Without `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` (or with `TRACING=off`) every call is a no-op and the package is not imported. Tests and evals never export.
- **Never breaks a request.** Every tracing call is wrapped; an SDK or network failure is swallowed and counted in a log line with the trace id only.
- **Serverless flush.** Vercel can freeze an instance as soon as the response is sent, so a traced request flushes before returning (about one HTTPS call to Langfuse). This adds latency to traced requests; set `TRACING=off` to remove it.
- **Region.** `LANGFUSE_HOST` defaults to `https://cloud.langfuse.com` (EU); use `https://us.cloud.langfuse.com` for a US project. Environment is `VERCEL_ENV` or `local`; release is the git SHA on Vercel.
- **Dependency.** `langfuse==5.0.4` moves from the `tracing` extra into the default dependencies because Vercel installs only those (cold-start cost: the Langfuse SDK and OpenTelemetry packages; no spaCy-sized weight). The extra stays as an alias.

## Not included
Prompt management, datasets, scores and evaluators in Langfuse; full-text payloads (a possible later switch for synthetic data, behind an explicit flag); alerting; a self-hosted Langfuse; cost budgets (the adapter's daily cap stays the control).

## Tests (written with the code)
Disabled means no export; metadata-only (the leak test, with a mutation check that fails when `clean()` is removed); LLM generation carries model, outcome, tokens and cost, and the Langfuse trace id equals the one derived from `X-Trace-Id`; one request gives one trace with the generation nested under the root; a failing exporter does not change a response; guard events carry counts and codes only.
