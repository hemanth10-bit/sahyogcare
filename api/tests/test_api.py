import sys
import types

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from api import auth as auth_mod
from api.app import create_app
from api.errors import ApiError, install_handlers
from api.idempotency import idempotency_key, idempotent


def test_health_has_trace_id(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.headers["X-Trace-Id"]
    assert client.get("/health", headers={"X-Trace-Id": "abc"}).headers["X-Trace-Id"] == "abc"


def test_api_prefix_is_stripped(client):
    assert client.get("/api/health").status_code == 200


def test_login_returns_token_with_patient_claim(client, patient_id):
    tok = client.post("/auth/login", json={"patient_id": patient_id}).json()["token"]
    assert auth_mod.verify_token(tok) == patient_id


def test_login_rejects_bad_patient_id(client):
    r = client.post("/auth/login", json={"patient_id": "nope"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_request"
    assert r.json()["error"]["trace_id"]


def test_token_tamper_and_expiry_rejected(patient_id):
    tok = auth_mod.issue_token(patient_id)
    claims, sig = tok.split(".")
    with pytest.raises(ApiError):
        auth_mod.verify_token(claims + "." + sig[:-2] + "AA")
    with pytest.raises(ApiError):
        auth_mod.verify_token(auth_mod.issue_token(patient_id, ttl_s=-1))
    with pytest.raises(ApiError):
        auth_mod.verify_token("garbage")


def _lane(monkeypatch, module: str, marker: str):
    """Install a fake lane package exposing build_router, as the real lanes will."""

    def build_router(get_patient_id):
        r = APIRouter()

        @r.get("/whoami")
        def whoami(pid: str = Depends(get_patient_id)):
            return {"pid": pid, "lane": marker}

        return r

    parts = module.split(".")
    for i in range(1, len(parts) + 1):
        name = ".".join(parts[:i])
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    sys.modules[module].build_router = build_router


def test_lane_routers_mounted_and_require_bearer(monkeypatch, patient_id):
    _lane(monkeypatch, "services.scheduling.api", "w1")
    _lane(monkeypatch, "services.records.api", "w2")
    monkeypatch.setitem(sys.modules, "services.scheduling.desk_api", None)  # this test is about w1 and w2
    monkeypatch.setitem(sys.modules, "services.scribe.api", None)
    c = TestClient(create_app())
    assert c.app.state.lanes == ["w1", "w2"]
    assert c.get("/w1/whoami").status_code == 401
    assert c.get("/w2/whoami").json()["error"]["code"] == "unauthorized"
    tok = c.post("/auth/login", json={"patient_id": patient_id}).json()["token"]
    r = c.get("/w1/whoami", headers={"Authorization": f"Bearer {tok}"})
    assert r.json() == {"pid": patient_id, "lane": "w1"}


def test_boots_without_lanes(monkeypatch):
    # a None entry makes the import raise ImportError, as when the lane has not merged
    monkeypatch.setitem(sys.modules, "services.scheduling.api", None)
    monkeypatch.setitem(sys.modules, "services.records.api", None)
    monkeypatch.setitem(sys.modules, "services.scheduling.desk_api", None)
    monkeypatch.setitem(sys.modules, "services.scribe.api", None)
    assert create_app().state.lanes == []


def test_cors_limited_to_configured_origins(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example")
    c = TestClient(create_app())
    ok = c.get("/health", headers={"Origin": "https://app.example"})
    bad = c.get("/health", headers={"Origin": "https://evil.example"})
    assert ok.headers["access-control-allow-origin"] == "https://app.example"
    assert "access-control-allow-origin" not in bad.headers


def test_idempotent_replays_and_scopes_by_patient(client):
    n = {"calls": 0}

    def fn():
        n["calls"] += 1
        return {"booking": n["calls"]}

    assert idempotent("p1", "w1/choose", "k1", fn) == {"booking": 1}
    assert idempotent("p1", "w1/choose", "k1", fn) == {"booking": 1}
    assert n["calls"] == 1
    assert idempotent("p2", "w1/choose", "k1", fn) == {"booking": 2}  # another patient's key never collides


def test_idempotency_key_required_and_header_wins():
    assert idempotency_key("h", "b") == "h"
    assert idempotency_key(None, "b") == "b"
    with pytest.raises(ApiError):
        idempotency_key(None, None)
    with pytest.raises(ApiError):
        idempotency_key("x" * 129, None)


def test_unhandled_error_has_contract_shape():
    app = FastAPI()
    install_handlers(app)

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret detail")

    r = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal"
    assert "secret" not in r.text


def test_pages_are_served_and_api_routes_still_win(client):
    # Vercel sends every path to this app, so the pages must come from here (not a static output dir)
    home = client.get("/")
    assert home.status_code == 200 and "text/html" in home.headers["content-type"]
    assert client.get("/find-doctor.html").status_code == 200
    assert client.get("/app.js").status_code == 200
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/health").json()["status"] == "ok"


def test_demo_patients_lists_only_synthetic_uuids(client):
    # the pages once sent placeholder ids ("pt-001"), which /auth/login rejects as invalid body.patient_id
    import os
    import uuid

    import psycopg

    tag = uuid.uuid4().hex[:8]
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        syn = c.execute("insert into patient (name, synthetic) values (%s, true) returning patient_id", (f"Demo {tag}",)).fetchone()[0]
        real = c.execute("insert into patient (name, synthetic) values (%s, false) returning patient_id", (f"Real {tag}",)).fetchone()[0]
        try:
            rows = client.get("/demo/patients").json()
            ids = {r["patient_id"] for r in rows}
            assert str(syn) in ids and str(real) not in ids
            assert client.post("/auth/login", json={"patient_id": str(syn)}).status_code == 200
        finally:
            c.execute("delete from patient where patient_id in (%s, %s)", (syn, real))


def test_front_desk_router_is_mounted_and_needs_staff():
    c = TestClient(create_app())
    assert "desk" in c.app.state.lanes
    assert c.get("/desk/queue").status_code == 401
