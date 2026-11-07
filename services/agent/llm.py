"""The single LLM adapter (S8, RULES A6). Nothing else imports a provider SDK or calls a model.

Every call has a schema, timeout, fallback and trace id. Tests and local work use FakeLLMClient.
"""
import json
import logging
import os
import threading
import time
from datetime import date
from typing import Protocol

import httpx
from pydantic import BaseModel, ValidationError

from . import tracing

log = logging.getLogger("sahyog.llm")


class LLMError(Exception):
    pass


class LLMClient(Protocol):
    def complete(self, prompt: str, schema: type[BaseModel], *, trace_id: str, timeout_s: float = 20) -> BaseModel: ...


def schema_defaults(schema: type[BaseModel]) -> BaseModel:
    """A valid instance with zero values for required fields. This is the fallback every failed call returns."""
    vals = {n: _zero(f.annotation) for n, f in schema.model_fields.items() if f.is_required()}
    return schema.model_validate(vals)


def _zero(tp):
    origin = getattr(tp, "__origin__", None)
    if tp is str:
        return ""
    if tp is bool:
        return False
    if tp is int:
        return 0
    if tp is float:
        return 0.0
    if origin is list or tp is list:
        return []
    if origin is dict or tp is dict:
        return {}
    if isinstance(tp, type) and issubclass(tp, BaseModel):
        return schema_defaults(tp)
    return None


class FakeLLMClient:
    """Deterministic. `canned` maps a prompt substring to a response (model or dict); else schema defaults."""

    def __init__(self, canned: dict[str, BaseModel | dict] | None = None):
        self.canned = canned or {}
        # (trace_id, schema name) only: the prompt may hold identified text and must not be kept
        self.calls: list[tuple[str, str]] = []

    def complete(self, prompt: str, schema: type[BaseModel], *, trace_id: str, timeout_s: float = 20) -> BaseModel:
        self.calls.append((trace_id, schema.__name__))
        with tracing.observation(f"llm.{schema.__name__}", as_type="generation", trace_id=trace_id, model="fake") as obs:
            for needle, resp in self.canned.items():
                if needle in prompt:
                    obs.set(outcome="ok", canned=True)
                    return resp if isinstance(resp, schema) else schema.model_validate(resp)
            obs.set(outcome="defaults", canned=False)
            return schema_defaults(schema)


class DailyCap:
    """In-process USD cap per day. Serverless instances do not share it, so it is a floor, not a ledger."""

    def __init__(self, cap_usd: float):
        self.cap, self.day, self.spent = cap_usd, date.today(), 0.0
        self._lock = threading.Lock()

    def check(self) -> None:
        with self._lock:
            if date.today() != self.day:
                self.day, self.spent = date.today(), 0.0
            if self.spent >= self.cap:
                raise LLMError("daily LLM spend cap reached")

    def add(self, usd: float) -> None:
        with self._lock:
            self.spent += usd


class OpenRouterClient:
    """OpenAI-compatible chat completions over httpx. Any failure returns the schema defaults (fallback)."""

    URL = "https://openrouter.ai/api/v1/chat/completions"

    def __init__(self, api_key: str | None = None, model: str | None = None, cap: DailyCap | None = None,
                 http: httpx.Client | None = None, retries: int = 1):
        self.api_key = api_key if api_key is not None else os.environ.get("OPENROUTER_API_KEY", "")
        self.model = model if model is not None else os.environ.get("OPENROUTER_MODEL", "")
        self.cap = cap or DailyCap(float(os.environ.get("LLM_DAILY_CAP_USD", "5")))
        self.http = http or httpx.Client()
        self.retries = retries

    def complete(self, prompt: str, schema: type[BaseModel], *, trace_id: str, timeout_s: float = 20) -> BaseModel:
        # the trace records the model, outcome, tokens and cost: never the prompt or the answer (ADR-21)
        with tracing.observation(
            f"llm.{schema.__name__}", as_type="generation", trace_id=trace_id, model=self.model or None
        ) as obs:
            return self._complete(prompt, schema, trace_id, timeout_s, obs)

    def _complete(self, prompt: str, schema: type[BaseModel], trace_id: str, timeout_s: float, obs) -> BaseModel:
        t0 = time.monotonic()
        reason = "ok"
        try:
            self.cap.check()
            if not self.api_key or not self.model:
                raise LLMError("not configured")
            body = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": "Reply with JSON only, matching this JSON schema: "
                     + json.dumps(schema.model_json_schema())},
                    {"role": "user", "content": prompt},
                ],
                "response_format": {"type": "json_object"},
            }
            headers = {"Authorization": f"Bearer {self.api_key}", "X-Title": "sahyog", "X-Trace-Id": trace_id}
            last: Exception | None = None
            for _ in range(self.retries + 1):
                try:
                    r = self.http.post(self.URL, json=body, timeout=timeout_s, headers=headers)
                    r.raise_for_status()
                    data = r.json()
                    use = data.get("usage", {}) or {}
                    self.cap.add(float(use.get("cost", 0) or 0))
                    obs.usage(input=use.get("prompt_tokens"), output=use.get("completion_tokens"), cost=use.get("cost"))
                    out = schema.model_validate_json(data["choices"][0]["message"]["content"])
                    obs.set(outcome="ok", fallback=False)
                    return out
                except (httpx.HTTPError, ValidationError, KeyError, IndexError, ValueError) as e:
                    last = e
            raise LLMError(type(last).__name__)
        except Exception as e:  # noqa: BLE001 - fallback: a model failure must never break the graph
            reason = type(e).__name__
        obs.set(outcome=reason, fallback=True)
        obs.fail(reason)
        # log the reason and ids only; the prompt may hold identified text
        log.warning("llm fallback trace=%s schema=%s reason=%s ms=%d", trace_id, schema.__name__, reason,
                    (time.monotonic() - t0) * 1000)
        return schema_defaults(schema)


def get_llm_client() -> LLMClient:
    if os.environ.get("LLM_BACKEND", "fake") == "openrouter":
        return OpenRouterClient()
    return FakeLLMClient()
