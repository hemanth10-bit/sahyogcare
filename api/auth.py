"""Authentication. Two modes, one rule: the patient id comes from a verified token only (S3).

- `supabase` (deployed, ADR-16): the bearer token is a Supabase Auth access token. It is verified by
  asking Supabase (`/auth/v1/user`), then mapped to a patient row, created on first sign-in.
- `stub` (local and tests, ADR-08): stub OTP, HMAC-SHA256 token carrying the patient id, stdlib only.
  The format is `base64url(claims).base64url(sig)`.

The mode fails closed: on Vercel (or APP_ENV=prod) it is `supabase` unless AUTH_MODE says otherwise,
so the passwordless stub login can never be reachable on a deployed site by accident.
"""

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from dataclasses import dataclass

import httpx
import psycopg
from fastapi import Header

from api.errors import ApiError
from api.profile import normalize_phone
from services.agent.db import database_url

TTL_S = 3600


def _key() -> bytes:
    k = os.environ.get("AUTH_SIGNING_KEY", "")
    if not k:
        if os.environ.get("VERCEL") or os.environ.get("APP_ENV") == "prod":
            raise ApiError(500, "internal", "AUTH_SIGNING_KEY not set")
        k = "dev-only-signing-key"  # local and tests only; never used when deployed
    return k.encode()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def issue_token(patient_id: str, ttl_s: int = TTL_S) -> str:
    claims = _b64(
        json.dumps({"sub": str(patient_id), "exp": int(time.time()) + ttl_s}).encode()
    )
    return (
        f"{claims}.{_b64(hmac.new(_key(), claims.encode(), hashlib.sha256).digest())}"
    )


def verify_token(token: str) -> str:
    """Return the patient id, or raise ApiError(401)."""
    try:
        claims_b64, sig = token.split(".")
        good = hmac.new(_key(), claims_b64.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(good, _unb64(sig)):
            raise ValueError("signature")
        claims = json.loads(_unb64(claims_b64))
        if claims["exp"] < time.time():
            raise ValueError("expired")
        return str(uuid.UUID(claims["sub"]))
    except ApiError:
        raise
    except Exception:  # noqa: BLE001 - any parse failure is a 401
        raise ApiError(401, "unauthorized", "invalid or expired token") from None


def get_patient_id(authorization: str | None = Header(default=None)) -> str:
    """Auth dependency. The only source of the patient id for scoped queries (S3)."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "unauthorized", "missing bearer token")
    if auth_mode() == "supabase":
        return verify_supabase_token(token)
    return verify_token(token)


# ---- Supabase Auth (ADR-16) ----

_http = httpx.Client(timeout=5)
_CACHE_S = 60  # a verified token is trusted this long; a revoked session stops working within a minute
_cache: dict[
    str, tuple[float, dict]
] = {}  # sha256(token) -> (expires_at, supabase user)


def auth_mode() -> str:
    mode = os.environ.get("AUTH_MODE", "").lower()
    if mode in ("stub", "supabase"):
        return mode
    return (
        "supabase"
        if os.environ.get("VERCEL") or os.environ.get("APP_ENV") == "prod"
        else "stub"
    )


def _fetch_user(token: str) -> dict:
    """Ask Supabase who this token belongs to. Raises ApiError; never returns an unverified user."""
    url, key = (
        os.environ.get("SUPABASE_URL", ""),
        os.environ.get("SUPABASE_PUBLISHABLE_KEY", ""),
    )
    if not url or not key:
        raise ApiError(500, "internal", "Supabase auth is not configured")
    try:
        r = _http.get(
            f"{url.rstrip('/')}/auth/v1/user",
            headers={"Authorization": f"Bearer {token}", "apikey": key},
        )
    except httpx.HTTPError:
        raise ApiError(
            503, "internal", "Sign-in service unavailable, please try again"
        ) from None
    if r.status_code in (401, 403):
        raise ApiError(401, "unauthorized", "invalid or expired token")
    if r.status_code != 200:
        raise ApiError(503, "internal", "Sign-in service unavailable, please try again")
    user = r.json()
    if not (user.get("email_confirmed_at") or user.get("confirmed_at")):
        raise ApiError(401, "unauthorized", "confirm your email first")
    return user


def _patient_for(user: dict) -> str:
    """The patient row for this Supabase user, created on first sign-in (real person: synthetic = false)."""
    uid = uuid.UUID(str(user["id"]))
    name = (
        str((user.get("user_metadata") or {}).get("full_name") or "").strip()[:120]
        or "New patient"
    )
    # the number asked for at sign-up rides in user_metadata; it is only a seed: validated here, and the
    # patient can change it in their profile afterwards. An invalid or missing one is stored as null.
    phone = normalize_phone((user.get("user_metadata") or {}).get("phone"))
    with psycopg.connect(database_url()) as c:
        row = c.execute(
            "select patient_id from patient where auth_user_id = %s", (uid,)
        ).fetchone()
        if row is None:
            row = c.execute(
                "insert into patient (name, phone, auth_user_id, synthetic) values (%s, %s, %s, false)"
                " on conflict (auth_user_id) do update set auth_user_id = excluded.auth_user_id returning patient_id",
                (name, phone, uid),
            ).fetchone()
    return str(row[0])


STAFF_ROLES = {"front_desk", "doctor", "pharmacist"}
_patients: dict[
    str, str
] = {}  # supabase user id -> patient id (the link never changes once made)


def verified_user(token: str) -> dict:
    """The Supabase user for a bearer token, verified with Supabase and cached for _CACHE_S seconds."""
    key = hashlib.sha256(token.encode()).hexdigest()
    hit = _cache.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    user = _fetch_user(token)
    if len(_cache) > 1000:
        _cache.clear()
    _cache[key] = (time.time() + _CACHE_S, user)
    return user


def role_of(user: dict) -> str:
    """`app_metadata` is writable only with the service key or in the Supabase dashboard. Never read the
    role from `user_metadata`: any signed-in user can set that themselves."""
    role = (user.get("app_metadata") or {}).get("role")
    return role if role in STAFF_ROLES else "patient"


def display_name(user: dict) -> str:
    return str((user.get("user_metadata") or {}).get("full_name") or "").strip()[:120]


def verify_supabase_token(token: str) -> str:
    """Patient id for a signed-in patient. Staff accounts are not patients and get 403 here."""
    user = verified_user(token)
    if role_of(user) != "patient":
        raise ApiError(
            403,
            "forbidden",
            "This is a staff account. Use the staff page for your role.",
        )
    uid = str(user["id"])
    if uid not in _patients:
        if len(_patients) > 1000:
            _patients.clear()
        _patients[uid] = _patient_for(user)
    return _patients[uid]


@dataclass(frozen=True)
class Staff:
    user_id: str
    role: str


def _bearer(authorization: str | None) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "unauthorized", "missing bearer token")
    return token


def _staff_user(authorization: str | None, role: str, label: str) -> dict:
    """The verified Supabase user, only if their admin-set role is `role`. The staff roles never mix:
    a doctor token cannot open the front desk and the reverse (each is a separate 403)."""
    token = _bearer(authorization)
    if auth_mode() != "supabase":
        raise ApiError(403, "forbidden", f"{label} sign-in needs Supabase auth.")
    user = verified_user(token)
    if role_of(user) != role:
        raise ApiError(403, "forbidden", f"This account is not {label} staff.")
    return user


def get_staff(authorization: str | None = Header(default=None)) -> Staff:
    """Auth dependency for /desk: front desk only. Staff exist only in supabase mode; the stub has no roles."""
    user = _staff_user(authorization, "front_desk", "front desk")
    return Staff(user_id=str(user["id"]), role="front_desk")


@dataclass(frozen=True)
class Doctor:
    user_id: str
    doctor_id: str  # the `doctor` row this account may act as (ADR-20)


def get_doctor(authorization: str | None = Header(default=None)) -> Doctor:
    """Auth dependency for /scribe. The link to a doctor row is `app_metadata.doctor_id`, set by an admin
    next to the role; like the role it is never read from `user_metadata`."""
    user = _staff_user(authorization, "doctor", "doctor")
    raw = (user.get("app_metadata") or {}).get("doctor_id")
    try:
        doctor_id = str(uuid.UUID(str(raw)))
    except ValueError:
        raise ApiError(
            403,
            "forbidden",
            "This doctor account is not linked to a doctor profile yet.",
        ) from None
    return Doctor(user_id=str(user["id"]), doctor_id=doctor_id)


def get_pharmacist(authorization: str | None = Header(default=None)) -> Staff:
    """Auth dependency for /pharmacy."""
    user = _staff_user(authorization, "pharmacist", "pharmacy")
    return Staff(user_id=str(user["id"]), role="pharmacist")


def get_identity(authorization: str | None = Header(default=None)) -> dict:
    """Who am I, without creating anything for staff: {patient_id, role, name}. Used by /me."""
    token = _bearer(authorization)
    if auth_mode() != "supabase":
        return {"patient_id": verify_token(token), "role": "patient", "name": None}
    user = verified_user(token)
    role = role_of(user)
    if role != "patient":
        return {"patient_id": None, "role": role, "name": display_name(user) or None}
    return {"patient_id": verify_supabase_token(token), "role": "patient", "name": None}
