"""Patient profile (ADR-19): validation, scope, sign-up phone, and what the front desk may see."""

import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from api import auth as auth_mod
from api.app import create_app
from api.profile import normalize_phone
from services.scheduling.repo import PgRepo

FULL = {
    "phone": "98765 43210",
    "dob": "1990-04-12",
    "address": "12 Lake Road, Pune 411001",
    "emergency_contact_name": "Ravi Kumar",
    "emergency_contact_phone": "+91 91234 56789",
}


@pytest.fixture
def db():
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        yield c
        c.execute("delete from desk_ticket")
        c.execute("delete from appointment")
        c.execute("delete from patient where auth_user_id is not null")


@pytest.fixture
def web(monkeypatch, db):
    """Supabase mode with fake users: tok-<name> is a patient, tok-staff-<name> is front desk. A user's
    sign-up phone is whatever `phones[name]` says (as if sent in user_metadata)."""
    monkeypatch.setenv("AUTH_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.test")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")
    auth_mod._cache.clear()
    auth_mod._patients.clear()
    ids, phones = {}, {}

    def fake_fetch(token):
        if not token.startswith("tok-"):
            raise auth_mod.ApiError(401, "unauthorized", "invalid or expired token")
        name = token[4:]
        meta = {"full_name": name.title()}
        if name in phones:
            meta["phone"] = phones[name]
        return {
            "id": ids.setdefault(name, str(uuid.uuid4())),
            "email_confirmed_at": "2026-11-02T00:00:00Z",
            "user_metadata": meta,
            "app_metadata": {"role": "front_desk"} if name.startswith("staff-") else {},
        }

    monkeypatch.setattr(auth_mod, "_fetch_user", fake_fetch)
    client = TestClient(create_app(), raise_server_exceptions=False)
    client.ids, client.phones = ids, phones
    yield client
    auth_mod._cache.clear()
    auth_mod._patients.clear()


def h(name, key=True):
    return {
        "Authorization": f"Bearer tok-{name}",
        **({"Idempotency-Key": uuid.uuid4().hex} if key else {}),
    }


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("9876543210", "+919876543210"),
        ("98765 43210", "+919876543210"),
        ("098765-43210", "+919876543210"),
        ("919876543210", "+919876543210"),
        ("+91 (98765) 43210", "+919876543210"),
        ("+44 7700 900123", "+447700900123"),
        ("  ", None),
        (None, None),
        ("12345", None),  # too short
        ("5876543210", None),  # Indian mobiles start 6-9
        ("98765432101234", None),  # no country code and too long
        ("+0123456789", None),
        ("+1234567", None),  # fewer than 8 digits
        ("abc9876543210", None),
        ("+91 98765 4321O", None),  # letter O for zero
        ("٩٨٧٦٥٤٣٢١٠", None),  # non-ASCII digits are not accepted
    ],
)
def test_phone_normalisation(raw, expected):
    assert normalize_phone(raw) == expected


def test_signup_phone_is_saved_normalised_on_first_sign_in(web, db):
    web.phones["asha"] = "98765 43210"
    assert web.get("/profile", headers=h("asha")).json()["phone"] == "+919876543210"


def test_a_bad_or_missing_signup_phone_does_not_block_sign_in(web):
    web.phones["bob"] = "not a number"
    assert web.get("/profile", headers=h("bob")).json()["phone"] is None
    assert web.get("/profile", headers=h("cara")).json()["phone"] is None


def test_save_and_read_back_the_full_profile(web):
    r = web.put("/profile", headers=h("asha"), json=FULL)
    assert r.status_code == 200
    p = web.get("/profile", headers=h("asha")).json()
    assert (
        p["phone"] == "+919876543210"
        and p["emergency_contact_phone"] == "+919123456789"
    )
    assert p["dob"] == "1990-04-12" and p["address"] == FULL["address"]
    assert p["emergency_contact_name"] == "Ravi Kumar" and p["complete"] is True
    assert web.get("/me", headers=h("asha")).json()["profile_complete"] is True


def test_profile_is_incomplete_until_everything_is_given_and_clearing_works(web):
    web.put("/profile", headers=h("asha"), json={"phone": "9876543210"})
    assert web.get("/profile", headers=h("asha")).json()["complete"] is False
    assert web.get("/me", headers=h("asha")).json()["profile_complete"] is False
    web.put("/profile", headers=h("asha"), json=FULL)
    web.put(
        "/profile", headers=h("asha"), json={**FULL, "address": "  "}
    )  # blank clears the field
    p = web.get("/profile", headers=h("asha")).json()
    assert p["address"] is None and p["complete"] is False


@pytest.mark.parametrize(
    "patch,fragment",
    [
        ({"phone": "123"}, "mobile number"),
        ({"dob": "12/04/1990"}, "real date"),
        ({"dob": "2999-01-01"}, "not possible"),
        ({"dob": "1850-01-01"}, "not possible"),
        ({"emergency_contact_name": "Ravi"}, "both"),  # a name with no number
        ({"emergency_contact_phone": "9123456789"}, "both"),  # a number with no name
        ({"emergency_contact_phone": "123"}, "emergency contact"),
    ],
)
def test_invalid_input_is_refused_with_a_clear_message_and_changes_nothing(
    web, patch, fragment
):
    web.put("/profile", headers=h("asha"), json={"phone": "9876543210"})
    body = {**{k: None for k in FULL}, **patch}
    if "emergency_contact_name" in patch and "emergency_contact_phone" not in patch:
        body["emergency_contact_phone"] = None
    r = web.put("/profile", headers=h("asha"), json=body)
    assert r.status_code == 422 and fragment in r.json()["error"]["message"]
    assert (
        web.get("/profile", headers=h("asha")).json()["phone"] == "+919876543210"
    )  # untouched


def test_error_messages_never_echo_what_was_typed(web):
    r = web.put("/profile", headers=h("asha"), json={"phone": "SECRET-123-zebra"})
    assert "zebra" not in r.text and "SECRET" not in r.text


def test_too_long_address_is_refused(web):
    assert (
        web.put("/profile", headers=h("asha"), json={"address": "x" * 301}).status_code
        == 422
    )


def test_saving_needs_an_idempotency_key_and_a_retry_changes_nothing(web):
    assert (
        web.put("/profile", headers=h("asha", key=False), json=FULL).status_code == 400
    )
    first = web.put("/profile", headers=h("asha"), json=FULL).json()
    again = web.put("/profile", headers=h("asha"), json=FULL).json()
    assert first == again


def test_a_patient_only_ever_reads_and_writes_their_own_profile(web):
    web.put("/profile", headers=h("asha"), json=FULL)
    other = web.get("/profile", headers=h("ben")).json()
    assert (
        other["name"] == "Ben" and other["phone"] is None and other["address"] is None
    )
    web.put("/profile", headers=h("ben"), json={"phone": "9000000099"})
    assert (
        web.get("/profile", headers=h("asha")).json()["phone"] == "+919876543210"
    )  # not overwritten
    assert web.get("/profile").status_code == 401


def test_staff_accounts_have_no_profile(web):
    assert web.get("/profile", headers=h("staff-meena")).status_code == 403
    assert web.put("/profile", headers=h("staff-meena"), json=FULL).status_code == 403


def test_desk_sees_the_phone_everywhere_and_the_emergency_contact_only_on_emergencies(
    web, db
):
    web.put("/profile", headers=h("asha"), json=FULL)
    pid = db.execute(
        "select patient_id from patient where auth_user_id = %s", (web.ids["asha"],)
    ).fetchone()[0]
    repo = PgRepo()
    repo.create_desk_ticket(
        kind="emergency",
        patient_id=str(pid),
        reason="chest_pain",
        session_id="a1",
        trace_id="t",
    )
    repo.create_desk_ticket(
        kind="front_desk",
        patient_id=str(pid),
        reason="low_confidence",
        session_id="a2",
        trace_id="t",
    )
    tickets = {
        t["kind"]: t
        for t in web.get("/desk/queue", headers=h("staff-meena")).json()["tickets"]
    }
    assert tickets["emergency"]["patient"]["phone"] == "+919876543210"
    assert tickets["emergency"]["emergency_contact"] == {
        "name": "Ravi Kumar",
        "phone": "+919123456789",
    }
    assert tickets["front_desk"]["patient"]["phone"] == "+919876543210"
    assert tickets["front_desk"]["emergency_contact"] is None  # minimum necessary


def test_the_queue_list_never_carries_address_or_date_of_birth(web, db):
    web.put("/profile", headers=h("asha"), json=FULL)
    pid = db.execute(
        "select patient_id from patient where auth_user_id = %s", (web.ids["asha"],)
    ).fetchone()[0]
    PgRepo().create_desk_ticket(
        kind="emergency",
        patient_id=str(pid),
        reason="chest_pain",
        session_id="z1",
        trace_id="t",
    )
    raw = web.get("/desk/queue", headers=h("staff-meena")).text
    assert (
        "Lake Road" not in raw
        and "1990-04-12" not in raw
        and "address" not in raw
        and "dob" not in raw
    )


def test_an_emergency_for_a_patient_with_no_contact_details_says_none_not_a_blank(
    web, db
):
    web.get(
        "/profile", headers=h("cara")
    )  # signs in, creates the patient with no phone
    pid = db.execute(
        "select patient_id from patient where auth_user_id = %s", (web.ids["cara"],)
    ).fetchone()[0]
    PgRepo().create_desk_ticket(
        kind="emergency",
        patient_id=str(pid),
        reason="chest_pain",
        session_id="n1",
        trace_id="t",
    )
    [t] = web.get("/desk/queue", headers=h("staff-meena")).json()["tickets"]
    assert t["patient"]["phone"] is None and t["emergency_contact"] is None
