"""Observability (ADR-21): off by default, metadata only, never breaks a request, one trace per request."""

import json
import uuid

import httpx
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import BaseModel

from services.agent import tracing
from services.agent.llm import FakeLLMClient, OpenRouterClient

PROMPT = "Patient Meera Iyer says her chest feels tight since yesterday evening and she takes warfarin daily"
ANSWER = "specialtyname cardiologyanswer"


class Triage(BaseModel):
    specialty: str
    confidence: float = 0.5


@pytest.fixture
def spans():
    """A real Langfuse client that exports to memory instead of the network."""
    from langfuse import Langfuse

    exp = InMemorySpanExporter()
    client = Langfuse(
        public_key="pk-"
        + uuid.uuid4().hex,  # one client per public key, so each test gets its own
        secret_key="sk-test",
        base_url="http://127.0.0.1:9",
        span_exporter=exp,
        tracing_enabled=True,
    )
    tracing.configure(client)
    yield lambda: (client.flush(), exp.get_finished_spans())[1]
    tracing.reset()


def attrs(span) -> dict:
    return dict(span.attributes)


def everything(spans_) -> str:
    """All text a span carries: names, attributes, events, status."""
    return json.dumps(
        [
            [
                s.name,
                attrs(s),
                [(e.name, dict(e.attributes)) for e in s.events],
                str(s.status.description),
            ]
            for s in spans_
        ],
        default=str,
    )


def openrouter(handler):
    return OpenRouterClient(
        api_key="k",
        model="vendor/model-x",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def good(req):
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {
                        "content": json.dumps({"specialty": ANSWER, "confidence": 0.9})
                    }
                }
            ],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30, "cost": 0.0021},
        },
    )


# ---------------------------------------------------------------- off by default
def test_without_keys_tracing_is_off_and_calls_still_work(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    tracing.reset()
    assert tracing.enabled() is False
    with tracing.observation("x", as_type="generation", trace_id="t") as obs:
        obs.set(a=1)
        obs.usage(input=1, output=2, cost=0.1)
        obs.fail("Boom")
    tracing.event("e", n=1)
    tracing.flush()
    assert FakeLLMClient().complete("hi", Triage, trace_id="t") == Triage(
        specialty="", confidence=0.5
    )


def test_tracing_off_switch_wins_over_keys(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-x")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-x")
    monkeypatch.setenv("TRACING", "off")
    tracing.reset()
    assert tracing.enabled() is False
    tracing.reset()


# ---------------------------------------------------------------- metadata only (S8, RULES: no identified data)
def test_clean_lets_numbers_and_short_tokens_through_and_withholds_text():
    out = tracing.clean(
        {
            "n": 3,
            "ok": True,
            "none": None,
            "code": "declined",
            "rule": "chest_pain.radiating",
            "sentence": "Patient Meera Iyer has chest pain",
            "long": "a" * 41,
            "name": "Meera",  # a single word still looks like a token: callers must never pass names
            "obj": {"x": 1},
            "ids": ["a_b", "two words"],
        }
    )
    assert out["n"] == 3 and out["ok"] is True and out["none"] is None
    assert out["code"] == "declined" and out["rule"] == "chest_pain.radiating"
    assert out["sentence"] == tracing.WITHHELD and out["long"] == tracing.WITHHELD
    assert "obj" not in out
    assert out["ids"] == ["a_b", tracing.WITHHELD]


def test_a_model_call_exports_no_prompt_and_no_answer(spans):
    out = openrouter(good).complete(PROMPT, Triage, trace_id="trace-privacy")
    assert out.specialty == ANSWER  # the caller still gets the answer
    dump = everything(spans())
    for word in (
        "Meera",
        "Iyer",
        "chest",
        "warfarin",
        "yesterday",
        "cardiologyanswer",
        ANSWER,
    ):
        assert word not in dump, word
    for s in spans():
        assert "langfuse.observation.input" not in attrs(
            s
        ) and "langfuse.observation.output" not in attrs(s)


def test_if_clean_is_removed_the_leak_test_fails(spans, monkeypatch):
    """Mutation check: the guard is what keeps text out, not luck."""
    monkeypatch.setattr(tracing, "clean", lambda meta: meta)
    with tracing.observation("leak", sentence=PROMPT):
        pass
    assert "warfarin" in everything(spans())


# ---------------------------------------------------------------- what is recorded
def test_a_generation_carries_model_outcome_tokens_cost_and_a_derived_trace_id(spans):
    openrouter(good).complete(PROMPT, Triage, trace_id="req-abc")
    (g,) = spans()
    a = attrs(g)
    assert g.name == "llm.Triage" and a["langfuse.observation.type"] == "generation"
    assert a["langfuse.observation.model.name"] == "vendor/model-x"
    assert json.loads(a["langfuse.observation.usage_details"]) == {
        "input": 120,
        "output": 30,
    }
    assert json.loads(a["langfuse.observation.cost_details"]) == {"total": 0.0021}
    assert json.loads(a["langfuse.observation.metadata.outcome"]) == "ok"
    from langfuse import Langfuse

    assert format(g.context.trace_id, "032x") == Langfuse.create_trace_id(
        seed="req-abc"
    )  # X-Trace-Id finds it


def test_a_failed_model_call_is_recorded_as_a_fallback_with_the_failure_class(spans):
    def boom(req):
        return httpx.Response(500)

    out = openrouter(boom).complete(PROMPT, Triage, trace_id="t")
    assert out == Triage(specialty="", confidence=0.5)  # the caller got the fallback
    (g,) = spans()
    a = attrs(g)
    assert json.loads(a["langfuse.observation.metadata.fallback"]) is True
    assert json.loads(a["langfuse.observation.metadata.outcome"]) == "LLMError"
    assert a["langfuse.observation.level"] == "ERROR"
    assert "Meera" not in everything(spans())


# ---------------------------------------------------------------- never breaks the caller
def test_a_tracing_failure_never_changes_the_result(spans, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("langfuse is down")

    monkeypatch.setattr(tracing._get(), "start_as_current_observation", broken)
    monkeypatch.setattr(tracing._get(), "create_event", broken)
    monkeypatch.setattr(tracing._get(), "flush", broken)
    assert openrouter(good).complete(PROMPT, Triage, trace_id="t").specialty == ANSWER
    tracing.event("e", n=1)
    tracing.flush()


def test_the_bodys_own_exception_passes_through_and_is_marked_on_the_span(spans):
    with pytest.raises(ZeroDivisionError), tracing.observation("work"):
        raise ZeroDivisionError
    (s,) = spans()
    assert attrs(s)["langfuse.observation.level"] == "ERROR"
    assert attrs(s)["langfuse.observation.status_message"] == "ZeroDivisionError"


# ---------------------------------------------------------------- one trace per request
@pytest.fixture
def api(spans, monkeypatch):
    from fastapi.testclient import TestClient

    from api.app import create_app

    monkeypatch.setenv("AUTH_MODE", "stub")
    return TestClient(create_app(), raise_server_exceptions=False)


def test_a_request_is_one_trace_with_the_route_not_the_url_and_skips_health(api, spans):
    api.get("/health", headers={"X-Trace-Id": "skip-me"})
    assert spans() == ()  # health checks are not traced
    r = api.get("/doctors/by-specialty/does-not-exist", headers={"X-Trace-Id": "req-1"})
    assert r.headers["X-Trace-Id"] == "req-1"
    from langfuse import Langfuse

    roots = [s for s in spans() if s.name == "http.request"]
    assert len(roots) == 1
    a = attrs(roots[0])
    assert format(roots[0].context.trace_id, "032x") == Langfuse.create_trace_id(
        seed="req-1"
    )
    assert json.loads(a["langfuse.observation.metadata.method"]) == "GET"
    assert "does-not-exist" not in everything(spans())  # no URL with its parameters


def test_children_and_events_nest_under_the_open_span_across_a_thread_and_a_foreign_span(
    spans,
):
    """The web framework opens its own OpenTelemetry spans between ours; parents must not depend on them."""
    import asyncio

    from fastapi.concurrency import run_in_threadpool
    from opentelemetry import trace

    async def go():
        with (
            tracing.observation("root", trace_id="t-nest", root=True),
            trace.get_tracer("framework").start_as_current_span("foreign"),
        ):
            await run_in_threadpool(lambda: tracing.event("ev", n=1))
            await run_in_threadpool(
                lambda: openrouter(good).complete(PROMPT, Triage, trace_id="t-nest")
            )

    asyncio.run(go())
    ss = {x.name: x for x in spans()}
    root = ss["root"].context.span_id
    assert ss["ev"].parent.span_id == root and ss["llm.Triage"].parent.span_id == root
    assert "foreign" not in ss  # not exported, and nothing points at it


def test_model_names_with_an_at_sign_or_a_long_slug_are_kept_but_a_sentence_is_not(
    spans,
):
    with tracing.observation("embed", as_type="embedding", model="@cf/baai/bge-m3"):
        pass
    with tracing.observation(
        "llm.X", as_type="generation", model="Meera Iyer has chest pain"
    ):
        pass
    got = {x.name: attrs(x)["langfuse.observation.model.name"] for x in spans()}
    assert got["embed"] == "@cf/baai/bge-m3" and got["llm.X"] == tracing.WITHHELD
