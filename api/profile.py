"""Patient profile: mobile number, date of birth, address, emergency contact (ADR-19).

Every route is scoped to the signed-in patient (id from the verified token, S3). Values are validated
and normalised here; nothing below logs them (identified data). Not in this module: who may SEE them.
The front desk reads phone (and the emergency contact on emergency cards) through services/scheduling/desk.py.
"""

import re
from collections.abc import Callable
from datetime import date
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from api.errors import ApiError
from services.agent.db import database_url

Key = Annotated[str | None, Header(alias="Idempotency-Key", max_length=128)]
FIELDS = (
    "phone",
    "dob",
    "address",
    "emergency_contact_name",
    "emergency_contact_phone",
)


def normalize_phone(raw: Any) -> str | None:
    """E.164 or None. Indian mobiles may be given as 10 digits, 0 + 10 digits, 91 + 10 digits or +91...;
    any other number needs its country code with a leading +. Spaces, dashes, dots and brackets are ignored."""
    if raw is None:
        return None
    s = re.sub(r"[\s\-().]", "", str(raw))
    plus = s.startswith("+")
    digits = s[1:] if plus else s
    if not re.fullmatch(r"[0-9]+", digits or ""):
        return None
    if plus:
        return "+" + digits if 8 <= len(digits) <= 15 and digits[0] != "0" else None
    if len(digits) == 10 and digits[0] in "6789":
        return "+91" + digits
    if len(digits) == 11 and digits[0] == "0" and digits[1] in "6789":
        return "+91" + digits[1:]
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return "+" + digits
    return None


class ProfileIn(BaseModel):
    phone: str | None = Field(default=None, max_length=40)
    dob: str | None = Field(default=None, max_length=10)
    address: str | None = Field(default=None, max_length=300)
    emergency_contact_name: str | None = Field(default=None, max_length=100)
    emergency_contact_phone: str | None = Field(default=None, max_length=40)


def _blank(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


def clean(body: ProfileIn) -> dict[str, Any]:
    """Validated values ready to store (None clears a field). Error messages never repeat what was typed."""
    out: dict[str, Any] = {}
    phone = _blank(body.phone)
    out["phone"] = normalize_phone(phone) if phone else None
    if phone and out["phone"] is None:
        raise ApiError(
            422,
            "invalid_request",
            "That mobile number does not look right. Use 10 digits, or + and the country code.",
        )
    dob = _blank(body.dob)
    if dob:
        try:
            parsed = date.fromisoformat(dob)
        except ValueError:
            raise ApiError(
                422,
                "invalid_request",
                "Please enter your date of birth as a real date.",
            ) from None
        if parsed > date.today() or parsed < date(1900, 1, 1):
            raise ApiError(
                422, "invalid_request", "That date of birth is not possible."
            )
        out["dob"] = parsed
    else:
        out["dob"] = None
    out["address"] = _blank(body.address)
    name, ephone = (
        _blank(body.emergency_contact_name),
        _blank(body.emergency_contact_phone),
    )
    if bool(name) != bool(ephone):
        raise ApiError(
            422,
            "invalid_request",
            "Please give both the name and the mobile number of your emergency contact, or leave both empty.",
        )
    out["emergency_contact_name"] = name
    out["emergency_contact_phone"] = normalize_phone(ephone) if ephone else None
    if ephone and out["emergency_contact_phone"] is None:
        raise ApiError(
            422,
            "invalid_request",
            "The emergency contact's mobile number does not look right. Use 10 digits, or + and the country code.",
        )
    return out


def is_complete(profile: dict[str, Any]) -> bool:
    return all(profile.get(f) for f in FIELDS)


def load(patient_id: str) -> dict[str, Any]:
    with psycopg.connect(database_url(), connect_timeout=5) as c:
        row = c.execute(
            "select name, phone, dob, address, emergency_contact_name, emergency_contact_phone"
            " from patient where patient_id = %s",
            (patient_id,),
        ).fetchone()
    if row is None:
        raise ApiError(404, "not_found", "Profile not found.")
    prof = {
        "name": row[0],
        "phone": row[1],
        "dob": row[2].isoformat() if row[2] else None,
        "address": row[3],
        "emergency_contact_name": row[4],
        "emergency_contact_phone": row[5],
    }
    prof["complete"] = is_complete(prof)
    return prof


def build_profile_router(get_patient_id: Callable[..., Any]) -> APIRouter:
    router = APIRouter()

    @router.get("/profile")
    def get_profile(patient_id: Annotated[str, Depends(get_patient_id)]):
        return load(patient_id)

    @router.put("/profile")
    def put_profile(
        body: ProfileIn,
        patient_id: Annotated[str, Depends(get_patient_id)],
        idempotency_key: Key = None,
    ):
        if not idempotency_key:
            raise ApiError(
                400, "idempotency_key_required", "Send an Idempotency-Key header."
            )
        v = clean(body)  # replace all five fields; a retry stores the same values
        with psycopg.connect(database_url(), connect_timeout=5) as c:
            c.execute(
                "update patient set phone = %s, dob = %s, address = %s,"
                " emergency_contact_name = %s, emergency_contact_phone = %s where patient_id = %s",
                (
                    v["phone"],
                    v["dob"],
                    v["address"],
                    v["emergency_contact_name"],
                    v["emergency_contact_phone"],
                    patient_id,
                ),
            )
        return load(patient_id)

    return router
