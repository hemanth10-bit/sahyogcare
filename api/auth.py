"""Own token issuer (ADR-08): stub OTP, HMAC-SHA256 signed token carrying the patient id.

Stdlib only; no JWT dependency to pin. The format is `base64url(claims).base64url(sig)`.
"""
import base64
import hashlib
import hmac
import json
import os
import time
import uuid

from fastapi import Header

from api.errors import ApiError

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
    claims = _b64(json.dumps({"sub": str(patient_id), "exp": int(time.time()) + ttl_s}).encode())
    return f"{claims}.{_b64(hmac.new(_key(), claims.encode(), hashlib.sha256).digest())}"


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
    return verify_token(token)
