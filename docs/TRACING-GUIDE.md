# Reading the Langfuse traces: a field guide and glossary

How to read what this app sends to Langfuse (ADR-21), what each name and field means, and what to check when something looks wrong. Traces carry **metadata only**: names, counts, codes, timings, tokens and cost. They never carry a prompt, an answer, a transcript, a patient message, a name or note text. If you ever see free text in a trace, that is a bug: report it.

Where the code is: `services/agent/tracing.py` (the recording helpers and the privacy filter), `api/trace_middleware.py` (one trace per request). Setup is in `infra/DEPLOY.md`.

---

## 1. The big picture in one minute

- **One API request = one trace.** When the browser calls the API, the server opens a root span called `http.request`. Everything that request does (a model call, an embedding, a guard that fired) is recorded inside it.
- **A trace is a tree.** The root is the request; its children are the steps. Open a trace and read it top to bottom as "what happened, in what order, how long, how much it cost".
- **Only the Vercel function reports.** Static pages served from the CDN are not traced. Environment tells you where a record came from: `production` is the live site, `local` is a run on your machine.
- **Off unless configured.** Without `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` (or with `TRACING=off`) nothing is sent.

```
http.request                      <- the whole API call (method, route, status, total time)
├── w1.red_flag                   <- event: the emergency rules fired (rule ids only)
├── llm.SpecialtyMatch            <- generation: the model call (model, tokens, cost, outcome)
└── ...
```

(Which children appear depends on the request. The shapes below are what the code produces; compare them with your first real traces and tell me where they differ.)

---

## 2. How to find the trace for something you did

1. In the browser, open DevTools -> Network, click the API call, and copy the response header **`X-Trace-Id`** (error messages shown to users also quote it).
2. Langfuse does not store that string as is. It stores a 32-character id **derived from it**. To get it, run:
   ```
   uv run python -c "from langfuse import Langfuse; print(Langfuse.create_trace_id(seed='PASTE-THE-X-TRACE-ID'))"
   ```
   Paste the result into the trace search in Langfuse.
3. Or skip the id: filter by **Environment = production**, sort by time, and open the trace for the route you used.
4. Check the **Release** field on the trace. On Vercel it is the first 12 characters of the git commit that was deployed. If it is not the commit you expect, you are looking at an older deployment.

---

## 3. What each name means

### 3.1 Spans and generations (things that take time)

| Name | Type | Means | Fields to read |
|---|---|---|---|
| `http.request` | span (root) | One API call received by the Vercel function | `method` (GET or POST), `route` (the route pattern such as `/scribe/notes/{note_id}/sign`, never the real ids), `status` (HTTP status, for example 200, 401, 409), latency |
| `llm.SpecialtyMatch` | generation | The model mapped the patient's symptoms to a specialty (Find my doctor) | see below |
| `llm.AnswerDraft` | generation | The model drafted an answer to a records question (My records) | see below |
| `llm.ScribeDraft` | generation | The model structured a doctor's dictation into a SOAP draft (Scribe) | see below |
| `embed` | embedding | Text was turned into vectors (records upload or question) | `model` (the embedding model), `texts` (how many pieces), `dims` (vector size, 1,024), `outcome` |
| `stt.transcribe` | span | One audio chunk was turned into text (doctor dictation) | `audio_bytes` (size sent), `text_chars` (length of the text returned, never the text), `outcome` |
| `tracing.check` | span | The manual test from `python -m services.agent.tracing` | only in the `local` environment |

**Reading a `llm.*` generation**

| Field | Means |
|---|---|
| model | The model that was asked. `fake` means the offline stand-in, not a real model |
| `outcome` = `ok` | The model answered and the answer passed schema validation |
| `outcome` = `defaults` | (fake backend only) no canned answer matched, so empty defaults were returned |
| `outcome` = `LLMError` and `fallback` = true | The real call failed (HTTP error, bad JSON that failed validation, the daily spend cap, or the model not configured) and the **safe fallback** was returned, so the workflow carried on without the model's help. Level is `ERROR`. The exact cause is in the server log line, not in the trace |
| `canned` | (fake backend only) true if a test answer was matched |
| Usage / tokens | `input` and `output` token counts reported by the provider (absent when the provider does not report them) |
| Cost | Provider-reported cost for the call in US dollars (absent when not reported). The app also has its own daily cap, `LLM_DAILY_CAP_USD` |
| Latency | Time the model call took. The call has a timeout (20 s), so a latency near 20 s with a fallback means a timeout |

### 3.2 Events (things that happened, with no duration)

Events are small markers inside the request's trace. They record **that a guard fired and a count or a code**, never what was said.

| Event | Means | Fields |
|---|---|---|
| `w1.red_flag` | The emergency rules matched; the patient got the fixed emergency wording and no booking options | `rule_ids` (which rules matched, for example `chest_pain`, `stroke` or `breathing`), `crisis` (true for a mental-health crisis rule) |
| `scribe.grounded` | A draft note was checked against what the doctor said | `lines` (medicine lines kept), `warnings` (values the check dropped or cleared, such as a dose the doctor never said), `unspecified` (lines still saying "[doctor to specify]") |
| `scribe.sent_to_pharmacy` | The doctor clicked Send to pharmacy | `lines` (how many lines were sent or re-sent) |
| `scribe.sign_blocked` | The doctor tried to sign and the gate refused | `code`: `unspecified` (a line is not named), `not_sent` (never sent to the pharmacy), `waiting` (the pharmacy has not answered), `declined` (the pharmacy declined a line) |
| `pharmacy.answer` | The pharmacist answered a line | `action`: `confirmed`, `declined`, `dispensed`, `substituted`, `unavailable` |
| `tracing.check.event` | Test event from the manual check | `local` only |

A rise in `scribe.sign_blocked` with `code=waiting` means doctors are waiting on the pharmacy. A rise in `scribe.grounded` with high `warnings` means the model is inventing values that the grounding check keeps removing: a sign the drafting model needs attention.

---

## 4. Reading a trace: a worked pass

1. **Status first.** On `http.request`, read `status`. 2xx is fine. 401 means not signed in or an expired token. 403 means the wrong role for that page. 409 is a rule refusing (for example signing blocked). 5xx is a server fault.
2. **Total time.** The root span's latency is the whole request. Compare it with the sum of its children: the gap is the app's own work (database, validation).
3. **Find the slow child.** The slowest generation or embedding is usually the cause of a slow request.
4. **Level.** Anything at level `ERROR` has a status message with the failure class, for example `LLMError`.
5. **Fallback.** A generation with `fallback = true` means the answer the patient saw was produced **without** the model. That is by design, but a pattern of fallbacks is a quality or cost-cap problem.
6. **Events.** Read them in order: they tell you which guard acted and why in codes.

Rough patterns:

| You see | Usually means |
|---|---|
| `http.request` 200 with a `llm.SpecialtyMatch` child | A normal triage that reached the model |
| `http.request` 200 with `w1.red_flag` and no `llm.*` child | An emergency: the rules answered, no model was used, as designed (S1) |
| `llm.*` with `fallback = true`, level ERROR | The model failed or the spend cap was hit; the workflow used its safe default |
| `http.request` 409 with `scribe.sign_blocked` | The sign gate did its job; the `code` says which rule |
| `http.request` 401 with nothing under it | A request without a valid login; nothing else ran |
| An `embed` span with a long latency | The embedding service was slow (free tier waking up) |

---

## 5. Why some fields show `[withheld]`

`[withheld]` is the privacy filter at work. Every value recorded passes through `clean()`: numbers and booleans are kept; short tokens (letters, digits, `_ . : / -`, up to 40 characters, no spaces) are kept; anything else is replaced by `[withheld]`. A model name may also contain `@` and be up to 80 characters. Seeing `[withheld]` in a place where you expected a code means a value had spaces or was too long, and it is safe: nothing leaked. If it appears for a field that should be a code, the field needs a shorter, tokenised value.

Remember the limit: a **single word** passes the filter, so code must never pass a name or a medicine as a value. Only counts and fixed codes are passed today (a test checks this for the scribe flow).

---

## 6. Troubleshooting

| Symptom | Check |
|---|---|
| No traces at all from Vercel | Both `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` set for **Production**; a **new deployment** made after setting them (variables only apply to new deployments); `TRACING` is not `off`; `LANGFUSE_HOST` matches the region of the project (EU `https://cloud.langfuse.com`, US `https://us.cloud.langfuse.com`) |
| Traces stopped after a redeploy | You may have redeployed an **older** deployment, which brings back old code. Check the trace **Release** or the deployment's commit; promote the deployment built from the latest commit |
| Traces appear only for `local` | The Vercel variables are missing, or Vercel is serving a deployment without the tracing code |
| `http.request` but no `llm.*` | The request did not call the model (a plain GET, an emergency, or a cached path), or the backend is the fake client in that environment (look for model `fake`) |
| A trace is missing a few seconds after the request | Ingestion is asynchronous; wait a minute and refresh |
| Slower API responses after enabling tracing | A traced request waits for one send to Langfuse before it returns (a serverless instance can freeze right after the response). Set `TRACING=off` to remove it |
| Free text visible in a trace | A bug. Do not paste it anywhere; report the trace id so the offending field can be removed |

---

## 7. Glossary

**Trace.** The full record of one request, made of nested steps. Here, one API call.

**Span.** One step with a start time and a duration, such as the whole request or one speech-to-text call. Langfuse calls spans, generations and events together **observations**.

**Generation.** A span for a model call. It can carry the model name, token counts and cost.

**Embedding (observation type).** A span for turning text into vectors.

**Event.** A zero-duration marker recorded inside a trace ("a guard fired"). Here: counts and codes only.

**Root span.** The top span of a trace, `http.request`. Langfuse may show it with a placeholder parent; that is normal.

**Nesting / parent and child.** Steps run inside a request appear indented under it. This app passes the parent explicitly, because the web framework creates its own spans in between that Langfuse does not receive.

**Trace id.** The identifier of a trace. The app's own id (the `X-Trace-Id` response header) is turned into Langfuse's 32-character id by a fixed rule, so the same request always maps to the same trace.

**`X-Trace-Id`.** The HTTP header carrying the app's id. The server accepts one from the caller or makes one, and returns it on every response.

**Environment.** Where the record came from: `production` (the Vercel deployment's environment) or `local`.

**Release.** The deployed version, the first 12 characters of the git commit on Vercel. Use it to confirm which code produced a trace.

**Level.** Severity of an observation: `DEFAULT` for normal, `ERROR` for a failure. An error generation here usually means a fallback was used.

**Status message.** A short failure class on an `ERROR` observation, for example `LLMError`. Never a message with detail.

**Metadata.** The key-value fields attached to an observation (route, status, outcome, counts, codes). Everything in it passes through the privacy filter.

**Outcome.** The result of a step: `ok`, or the failure class (for example `LLMError`, or an HTTP error class for speech-to-text).

**Fallback.** What the model adapter returns when a model call fails: the empty defaults of the expected shape, so the workflow can continue safely.

**Usage / tokens.** Counts of input and output tokens a model call used, as reported by the provider. A token is a small piece of text, roughly three-quarters of a word.

**Cost.** The dollar cost of a model call as reported by the provider, shown per generation and summed per trace. The app's daily cap is a separate control.

**Latency.** How long a step took. For the root span, the time the API spent handling the request (it excludes the final send to Langfuse).

**Route template.** The route pattern, such as `/scribe/notes/{note_id}/sign`, recorded instead of the real URL so ids never appear.

**Route status.** The HTTP status returned: 2xx success, 4xx a refusal or mistake on the caller's side (401 not signed in, 403 wrong role, 404 not found, 409 conflict with a rule), 5xx a server fault.

**Guard event.** An event recording that a safety rule acted: a red-flag match, a grounding correction, a sign gate refusal.

**Grounding.** The check that every medicine, molecule and dose in a draft was actually said by the doctor. Its trace event records counts only.

**Red flag.** A symptom pattern that may be an emergency. The rules engine matches it before any model runs; the trace records only the rule ids.

**`[withheld]`.** The privacy filter's replacement for any value that looked like free text.

**Privacy filter (`clean()`).** The one function every trace value passes through. It keeps numbers, booleans and short tokens, replaces anything else, and drops objects.

**Flush.** Sending buffered trace data to Langfuse immediately. Done before a request returns because a serverless instance may freeze right after the response.

**Ingestion delay.** The short wait between a request and its trace being visible in Langfuse; usually seconds, sometimes a minute.

**OpenTelemetry (OTel).** The open standard for traces that Langfuse's SDK is built on. The web framework in this stack emits its own OTel spans per request; the app does not forward those.

**Langfuse.** The tracing product used here, hosted in the cloud (EU by default), configured to receive metadata only.

**Sampling.** Recording only some requests. Not used here: every traced request is recorded.

**ADR-21.** The decision record for this design: [`docs/adr/ADR-21-observability-langfuse.md`](adr/ADR-21-observability-langfuse.md).
