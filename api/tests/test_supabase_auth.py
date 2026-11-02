"""Supabase Auth mode (ADR-16): who may call, how a user becomes a patient, and that scope still holds."""

import os
import uuid

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from api import auth as auth_mod
from api.app import create_app


def purge_accounts():
    """Tests that sign people up must not leave rows behind: other tests expect only seeded patients."""
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        mine = "select patient_id from patient where auth_user_id is not null"
        c.execute(
            f"delete from document where patient_id in ({mine})"
        )  # cascades chunks and ingest jobs
        c.execute(f"delete from desk_ticket where patient_id in ({mine})")
        c.execute(f"delete from appointment where patient_id in ({mine})")
        c.execute("delete from patient where auth_user_id is not null")


@pytest.fixture(autouse=True)
def clean_accounts():
    yield
    purge_accounts()


@pytest.fixture
def sb(monkeypatch):
    """Supabase mode with a fake Supabase: tokens 'tok-<name>' belong to confirmed users (stable ids)."""
    monkeypatch.setenv("AUTH_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    auth_mod._cache.clear()
    auth_mod._patients.clear()
    users = {}

    def fake_fetch(token):
        if not token.startswith("tok-"):
            raise auth_mod.ApiError(401, "unauthorized", "invalid or expired token")
        name = token[4:]
        if name.startswith("unconfirmed"):
            raise auth_mod.ApiError(401, "unauthorized", "confirm your email first")
        uid = users.setdefault(name, str(uuid.uuid4()))
        return {
            "id": uid,
            "email_confirmed_at": "2026-11-02T00:00:00Z",
            "user_metadata": {"full_name": name.title()},
        }

    monkeypatch.setattr(auth_mod, "_fetch_user", fake_fetch)
    yield users
    auth_mod._cache.clear()
    auth_mod._patients.clear()


@pytest.fixture
def web():
    return TestClient(create_app(), raise_server_exceptions=False)


def bearer(name):
    return {"Authorization": f"Bearer tok-{name}"}


def test_stub_tokens_and_stub_routes_are_dead_in_supabase_mode(sb, web):
    stub_token = auth_mod.issue_token(str(uuid.uuid4()))  # a perfectly valid stub token
    assert (
        web.get("/me", headers={"Authorization": f"Bearer {stub_token}"}).status_code
        == 401
    )
    assert (
        web.post("/auth/login", json={"patient_id": str(uuid.uuid4())}).status_code
        == 404
    )
    assert (
        web.get("/demo/patients").status_code == 404
    )  # no list of patient ids to sign in as


def test_first_sign_in_creates_a_real_patient_and_later_ones_reuse_it(sb, web):
    first = web.get("/me", headers=bearer("asha")).json()
    assert first == {"name": "Asha", "role": "patient", "profile_complete": False}
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        rows = c.execute(
            "select patient_id, synthetic, name from patient where auth_user_id = %s",
            (sb["asha"],),
        ).fetchall()
    assert len(rows) == 1 and rows[0][1] is False  # not a demo patient
    web.get("/me", headers=bearer("asha"))
    with psycopg.connect(os.environ["DATABASE_URL"]) as c:
        n = c.execute(
            "select count(*) from patient where auth_user_id = %s", (sb["asha"],)
        ).fetchone()[0]
    assert n == 1


def test_missing_bad_and_unconfirmed_tokens_are_401(sb, web):
    assert web.get("/me").status_code == 401
    assert (
        web.get("/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
    )
    assert web.get("/me", headers=bearer("unconfirmed-bob")).status_code == 401


def test_config_exposes_only_the_public_values(sb, web):
    cfg = web.get("/config").json()
    assert cfg == {
        "auth_mode": "supabase",
        "supabase_url": "https://example.supabase.test",
        "supabase_key": "sb_publishable_test",
    }


def test_two_users_cannot_see_each_others_documents(sb, web):
    from evals.fakes import OverlapLLM, WordEmbedder
    from services.records import deps
    from services.records.tests.fakes import make_pdf

    deps.override(llm=OverlapLLM(), embedder=WordEmbedder())
    try:
        pdf = make_pdf(
            [
                "Lab report\nPatient: Carol\nHemoglobin 9.9 g/dL\nSecret marker zebra-quartz-77"
            ]
        )
        up = web.post(
            "/w2/documents",
            headers={**bearer("carol"), "Idempotency-Key": uuid.uuid4().hex},
            files={"file": ("lab.pdf", pdf, "application/pdf")},
        )
        assert (
            up.status_code == 202
        )  # background ingest has finished by the time TestClient returns
        mine = web.post(
            "/w2/ask",
            headers=bearer("carol"),
            json={"question": "What was my hemoglobin?"},
        ).json()
        assert not mine["refused"] and "9.9" in mine["answer"]
        theirs = web.post(
            "/w2/ask",
            headers=bearer("dave"),
            json={"question": "What was my hemoglobin?"},
        ).json()
        assert (
            theirs["refused"]
            and not theirs["citations"]
            and "9.9" not in theirs["answer"]
        )
        status = web.get(
            f"/w2/documents/{up.json()['document_id']}", headers=bearer("dave")
        )
        assert status.status_code == 404  # not even the existence of carol's document
    finally:
        deps.reset()


def test_mode_fails_closed_when_deployed(monkeypatch):
    monkeypatch.delenv("AUTH_MODE", raising=False)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    assert auth_mod.auth_mode() == "stub"
    monkeypatch.setenv("VERCEL", "1")
    assert (
        auth_mod.auth_mode() == "supabase"
    )  # deployed without AUTH_MODE: never the passwordless stub
    monkeypatch.setenv("AUTH_MODE", "stub")
    assert auth_mod.auth_mode() == "stub"  # an explicit choice is honoured


def test_supabase_call_shape_and_failure_modes(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.test/")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"], seen["apikey"] = (
            str(request.url),
            request.headers["authorization"],
            request.headers["apikey"],
        )
        token = request.headers["authorization"].removeprefix("Bearer ")
        return {
            "good": httpx.Response(
                200,
                json={
                    "id": str(uuid.uuid4()),
                    "email_confirmed_at": "2026-01-01T00:00:00Z",
                },
            ),
            "unconfirmed": httpx.Response(
                200, json={"id": str(uuid.uuid4()), "email_confirmed_at": None}
            ),
            "expired": httpx.Response(401, json={"msg": "bad jwt"}),
            "down": httpx.Response(502),
        }[token]

    monkeypatch.setattr(
        auth_mod, "_http", httpx.Client(transport=httpx.MockTransport(handler))
    )
    assert auth_mod._fetch_user("good")["id"]
    assert seen == {
        "url": "https://example.supabase.test/auth/v1/user",
        "auth": "Bearer good",
        "apikey": "sb_publishable_test",
    }
    for token, status in [("unconfirmed", 401), ("expired", 401), ("down", 503)]:
        with pytest.raises(auth_mod.ApiError) as e:
            auth_mod._fetch_user(token)
        assert e.value.status == status
    monkeypatch.delenv("SUPABASE_URL")
    with pytest.raises(auth_mod.ApiError) as e:
        auth_mod._fetch_user("good")
    assert e.value.status == 500
