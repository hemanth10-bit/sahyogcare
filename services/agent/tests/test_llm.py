import httpx
import pytest
from pydantic import BaseModel

from services.agent.llm import DailyCap, FakeLLMClient, OpenRouterClient, get_llm_client


class Triage(BaseModel):
    specialty: str
    confidence: float = 0.5


def transport(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def ok(content: str, cost=0.001):
    return lambda req: httpx.Response(200, json={"choices": [{"message": {"content": content}}],
                                                 "usage": {"cost": cost}})


def client(handler, **kw):
    return OpenRouterClient(api_key="k", model="m", http=transport(handler), **kw)


def test_fake_canned_and_defaults():
    f = FakeLLMClient({"chest": {"specialty": "cardiology", "confidence": 0.9}})
    assert f.complete("chest pain", Triage, trace_id="t1").specialty == "cardiology"
    d = f.complete("other", Triage, trace_id="t2")
    assert d == Triage(specialty="", confidence=0.5)
    assert f.calls == [("t1", "Triage"), ("t2", "Triage")]


def test_get_llm_client_defaults_to_fake(monkeypatch):
    monkeypatch.delenv("LLM_BACKEND", raising=False)
    assert isinstance(get_llm_client(), FakeLLMClient)
    monkeypatch.setenv("LLM_BACKEND", "openrouter")
    assert isinstance(get_llm_client(), OpenRouterClient)


def test_openrouter_valid_response():
    r = client(ok('{"specialty": "ent"}')).complete("p", Triage, trace_id="t")
    assert r.specialty == "ent"


def test_schema_violation_falls_back():
    r = client(ok('{"wrong": 1}'), retries=0).complete("p", Triage, trace_id="t")
    assert r == Triage(specialty="")


def test_timeout_falls_back_after_retry():
    calls = []

    def h(req):
        calls.append(1)
        raise httpx.ReadTimeout("slow")

    assert client(h, retries=1).complete("p", Triage, trace_id="t") == Triage(specialty="")
    assert len(calls) == 2


def test_retry_recovers():
    good = httpx.Response(200, json={"choices": [{"message": {"content": '{"specialty":"x"}'}}]})
    seq = iter([httpx.Response(500), good])
    assert client(lambda req: next(seq)).complete("p", Triage, trace_id="t").specialty == "x"


def test_daily_cap_blocks_calls():
    c = client(ok('{"specialty": "a"}', cost=0.02), cap=DailyCap(0.01))
    assert c.complete("p", Triage, trace_id="t").specialty == "a"  # first call spends past the cap
    assert c.complete("p", Triage, trace_id="t").specialty == ""  # second is refused: fallback


def test_unconfigured_never_calls_network():
    def h(req):
        pytest.fail("network call without config")

    c = OpenRouterClient(api_key="", model="", http=transport(h))
    assert c.complete("p", Triage, trace_id="t") == Triage(specialty="")


def test_log_has_trace_but_not_prompt(caplog):
    c = client(lambda req: httpx.Response(500), retries=0)
    with caplog.at_level("WARNING", logger="sahyog.llm"):
        c.complete("PATIENT-SECRET-TEXT", Triage, trace_id="trace-42")
    assert "trace-42" in caplog.text and "PATIENT-SECRET-TEXT" not in caplog.text
