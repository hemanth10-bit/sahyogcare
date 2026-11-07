"""FastAPI app. Lane routers are mounted when their packages exist so the app boots before lanes merge."""

import logging
import mimetypes
import os
import pathlib
import uuid
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from api.appointments import build_appointments_router
from api.auth import auth_mode, get_identity, get_patient_id, get_staff, issue_token
from api.errors import ApiError, install_handlers
from api.profile import build_profile_router
from api.profile import load as load_profile
from api.trace_middleware import TracingMiddleware
from services.agent.db import database_url

log = logging.getLogger("sahyog.api")


class LoginIn(BaseModel):
    patient_id: uuid.UUID


class LoginOut(BaseModel):
    token: str


def _mount_lanes(app: FastAPI) -> list[str]:
    mounted = []
    try:
        from services.scheduling.api import build_router as w1

        app.include_router(w1(get_patient_id), prefix="/w1")
        mounted.append("w1")
    except ImportError:
        log.info("W1 router not present; skipped")
    try:
        from services.records.api import build_router as w2

        app.include_router(w2(get_patient_id), prefix="/w2")
        mounted.append("w2")
    except ImportError:
        log.info("W2 router not present; skipped")
    try:
        from services.scheduling.desk_api import build_desk_router

        app.include_router(build_desk_router(get_staff), prefix="/desk")
        mounted.append("desk")
    except ImportError:
        log.info("front desk router not present; skipped")
    try:
        from api.auth import get_doctor, get_pharmacist
        from services.scribe.api import (
            build_doctor_router,
            build_pharmacy_router,
            build_visits_router,
        )

        app.include_router(build_doctor_router(get_doctor), prefix="/scribe")
        app.include_router(build_pharmacy_router(get_pharmacist), prefix="/pharmacy")
        app.include_router(build_visits_router(get_patient_id))
        mounted.append("scribe")
    except ImportError:
        log.info("scribe routers not present; skipped")
    return mounted


def create_app() -> FastAPI:
    # Vercel's Python runtime ships an older MIME table without WebP, so the photos were served as
    # application/octet-stream. Register it explicitly (idempotent) before StaticFiles looks types up.
    mimetypes.add_type("image/webp", ".webp")
    app = FastAPI(title="Sahyog Care Companion", docs_url="/docs")
    install_handlers(app)

    origins = [
        o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()
    ]
    # CORS is limited to configured origins; empty list means none
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["GET", "POST"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "X-Trace-Id",
        ],
        expose_headers=["X-Trace-Id"],
    )

    # inside the trace middleware below (which sets the trace id) and outside the routes (ADR-21)
    app.add_middleware(TracingMiddleware)

    @app.middleware("http")
    async def trace(request: Request, call_next):
        request.state.trace_id = request.headers.get("X-Trace-Id") or uuid.uuid4().hex
        # Vercel forwards the original /api/... path; the app serves from the root (docs/API-CONTRACT.md)
        path = request.scope["path"]
        if path == "/api" or path.startswith("/api/"):
            request.scope["path"] = path[4:] or "/"
        resp = await call_next(request)
        resp.headers["X-Trace-Id"] = request.state.trace_id
        return resp

    @app.get("/health")
    def health():
        try:
            with psycopg.connect(database_url(), connect_timeout=2) as c:
                c.execute("select 1")
            db = True
        except Exception:  # noqa: BLE001 - health must never raise
            db = False
        return {"status": "ok", "db": db}

    def stub_only():
        if auth_mode() != "stub":
            raise ApiError(404, "not_found", "Not found.")

    @app.get("/config")
    def config():
        # Public by design: the Supabase URL and publishable key ship to every browser anyway.
        mode = auth_mode()
        if mode != "supabase":
            return {"auth_mode": mode}
        return {
            "auth_mode": mode,
            "supabase_url": os.environ.get("SUPABASE_URL", ""),
            "supabase_key": os.environ.get("SUPABASE_PUBLISHABLE_KEY", ""),
        }

    @app.get("/me")
    def me(who: Annotated[dict, Depends(get_identity)]):
        if who["role"] != "patient":  # staff: no patient row, name from sign-up
            return {"name": who["name"], "role": who["role"]}
        prof = load_profile(who["patient_id"])
        return {"name": prof["name"], "role": "patient", "profile_complete": prof["complete"]}

    app.include_router(build_profile_router(get_patient_id))
    app.include_router(build_appointments_router(get_patient_id))

    @app.get("/demo/patients")
    def demo_patients():
        stub_only()
        # Login picker for the demo pages. Synthetic rows only: a real patient (synthetic=false) is
        # never listed, so this cannot leak one. The OTP is stubbed (ADR-08), so remove this route
        # before any real data goes in.
        with psycopg.connect(database_url(), connect_timeout=5) as c:
            rows = c.execute(
                "select patient_id, name from patient where synthetic order by name"
            ).fetchall()
        return [{"patient_id": str(r[0]), "name": r[1]} for r in rows]

    @app.post("/auth/login", response_model=LoginOut)
    def login(body: LoginIn):
        stub_only()
        # stub OTP (ADR-08): no code is checked; any known-format patient id gets a token
        return LoginOut(token=issue_token(str(body.patient_id)))

    app.state.lanes = _mount_lanes(app)
    # Pages are served by the same function (Vercel routes every path here). Mounted last so API
    # routes win; the /api prefix is stripped above before routing.
    web = pathlib.Path(__file__).resolve().parent.parent / "web"
    if web.is_dir():
        app.mount("/", StaticFiles(directory=web, html=True), name="web")
    return app
