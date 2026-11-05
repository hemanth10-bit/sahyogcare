"""Shared fake Supabase for the browser tests (ADR-16): the browser's calls to Supabase Auth are
intercepted by Playwright, and the API's token check is replaced in-process. Not pytest fixtures: each
test module wraps `supabase_site` in its own module-scoped fixture."""

from __future__ import annotations

import contextlib
import json
import os
import types
import uuid

import psycopg
import pytest
from playwright.sync_api import Page

AUTH_URL = "https://auth.test"
CORS = {
    "access-control-allow-origin": "*",
    "access-control-allow-headers": "*",
    "access-control-allow-methods": "*",
}


@contextlib.contextmanager
def supabase_site(serve):
    url = os.environ.get("DATABASE_URL", "")
    try:
        psycopg.connect(url, connect_timeout=3).close()
    except psycopg.Error:
        pytest.skip(
            "local Postgres not running (docker compose -f infra/docker-compose.yml up -d)"
        )

    from api import auth as auth_mod
    from api.app import create_app
    from data.seed import seed
    from evals.fakes import OverlapLLM, WordEmbedder
    from services.records import deps

    seed(url)
    deps.override(llm=OverlapLLM(), embedder=WordEmbedder())
    accounts: dict[str, dict] = {}  # email -> {password, name, confirmed, id, role?}

    def fake_fetch(token: str) -> dict:  # what Supabase would answer to /auth/v1/user
        acct = (
            accounts.get(token.removeprefix("tok-"))
            if token.startswith("tok-")
            else None
        )
        if acct is None:
            raise auth_mod.ApiError(401, "unauthorized", "invalid or expired token")
        if not acct["confirmed"]:
            raise auth_mod.ApiError(401, "unauthorized", "confirm your email first")
        return {
            "id": acct["id"],
            "email_confirmed_at": "2026-11-02T00:00:00Z",
            "user_metadata": {
                "full_name": acct["name"],
                **({"phone": acct["phone"]} if acct.get("phone") else {}),
            },
            # the role lives in app_metadata, which only an admin can set
            "app_metadata": {
                **({"role": acct["role"]} if acct.get("role") else {}),
                **({"doctor_id": acct["doctor_id"]} if acct.get("doctor_id") else {}),
            },
        }

    mp = pytest.MonkeyPatch()
    mp.setenv("AUTH_MODE", "supabase")
    mp.setenv("SUPABASE_URL", AUTH_URL)
    mp.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    mp.setattr(auth_mod, "_fetch_user", fake_fetch)
    auth_mod._cache.clear()
    auth_mod._patients.clear()
    try:
        yield types.SimpleNamespace(
            url=serve(create_app()), accounts=accounts, confirm_required=True
        )
    finally:
        mp.undo()
        deps.reset()


def add_account(
    site,
    email: str,
    name: str,
    role: str | None = None,
    password: str = "a-long-test-password",
    phone: str | None = None,
    doctor_id: str | None = None,
) -> str:
    """An already-confirmed account (staff are made by an admin, not by the sign-up form)."""
    site.accounts[email] = {
        "password": password,
        "name": name,
        "confirmed": True,
        "id": str(uuid.uuid4()),
        "role": role,
        "phone": phone,
        "doctor_id": doctor_id,  # which `doctor` row a doctor account may act as (admin-set, ADR-20)
    }
    return email


def purge_accounts():
    """Tests that sign people up must not leave rows behind: other tests expect only seeded patients."""
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        mine = "select patient_id from patient where auth_user_id is not null"
        c.execute(  # scribe rows reference appointments; signed notes cannot be deleted row by row (S6)
            "truncate rx_fulfilment, prescription, note_comment, clinical_note, encounter"
        )
        c.execute(
            f"delete from document where patient_id in ({mine})"
        )  # cascades chunks and ingest jobs
        c.execute(f"delete from desk_ticket where patient_id in ({mine})")
        c.execute(f"delete from appointment where patient_id in ({mine})")
        c.execute("delete from patient where auth_user_id is not null")


def reset_site(site) -> None:
    site.accounts.clear()
    site.confirm_required = True
    from api import auth as auth_mod

    auth_mod._cache.clear()
    auth_mod._patients.clear()


def fake_supabase(page: Page, site) -> None:
    """The browser's side of Supabase Auth (GoTrue): signup, password login, refresh, logout."""

    def handler(route, request):
        if request.method == "OPTIONS":
            return route.fulfill(status=204, headers=CORS)
        path, _, query = request.url.removeprefix(AUTH_URL + "/auth/v1").partition("?")
        body = request.post_data_json or {}

        def reply(status, obj=None):
            route.fulfill(
                status=status,
                content_type="application/json",
                headers=CORS,
                body=json.dumps(obj or {}),
            )

        def session(email):
            return {
                "access_token": f"tok-{email}",
                "refresh_token": f"refresh-{email}",
                "user": {"email": email},
            }

        if path == "/signup":
            email = body["email"]
            if email not in site.accounts:
                site.accounts[email] = {
                    "password": body["password"],
                    "name": body["data"]["full_name"],
                    "phone": body["data"].get("phone"),
                    "confirmed": not site.confirm_required,
                    "id": str(uuid.uuid4()),
                }
            acct = site.accounts[email]
            return reply(
                200,
                session(email)
                if acct["confirmed"]
                else {"id": acct["id"], "email": email},
            )
        if path == "/token" and "grant_type=password" in query:
            acct = site.accounts.get(body["email"])
            if not acct or acct["password"] != body["password"]:
                return reply(
                    400,
                    {
                        "error_code": "invalid_credentials",
                        "msg": "Invalid login credentials",
                    },
                )
            if not acct["confirmed"]:
                return reply(
                    400,
                    {"error_code": "email_not_confirmed", "msg": "Email not confirmed"},
                )
            return reply(200, session(body["email"]))
        if path == "/token" and "grant_type=refresh_token" in query:
            return reply(200, session(body["refresh_token"].removeprefix("refresh-")))
        if path == "/logout":
            return reply(204)
        return reply(404, {"msg": f"unexpected {path}"})

    page.route(f"{AUTH_URL}/**", handler)
