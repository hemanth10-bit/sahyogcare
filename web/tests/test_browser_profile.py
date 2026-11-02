"""Mobile number at sign-up, the profile page, and what the front desk sees (ADR-19), in a real browser."""

from __future__ import annotations

import os
import re
import uuid

import psycopg
import pytest
from playwright.sync_api import Page, expect
from supabase_fakes import (
    add_account,
    fake_supabase,
    purge_accounts,
    reset_site,
    supabase_site,
)


@pytest.fixture(scope="module")
def site(serve):
    with supabase_site(serve) as s:
        yield s


@pytest.fixture
def db(site):
    reset_site(site)
    site.confirm_required = False
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        yield c
        c.execute("delete from desk_ticket")
        c.execute("delete from appointment")
        c.execute("delete from patient where name like 'Desk Test %'")
    purge_accounts()


def open_form(page: Page, site, path: str = "profile.html") -> None:
    fake_supabase(page, site)
    page.goto(f"{site.url}/{path}?api={site.url}")
    page.click("#toggle-mode")


def sign_up(
    page: Page,
    site,
    path="profile.html",
    name="Asha Patel",
    phone="98765 43210",
    email="asha@example.test",
):
    open_form(page, site, path)
    page.fill("#fullname", name)
    if phone:
        page.fill("#phone", phone)
    page.fill("#email", email)
    page.fill("#password", "a-long-test-password")
    page.click("#signin-btn")


def row(db, email_id_name="Asha Patel"):
    return db.execute(
        "select phone, dob, address, emergency_contact_name, emergency_contact_phone from patient where name = %s",
        (email_id_name,),
    ).fetchone()


def test_signup_asks_for_a_mobile_number_checks_it_and_saves_it(page, site, db):
    sign_up(page, site, phone=None)
    expect(
        page.get_by_text("Please fill in your name, mobile number, email and password.")
    ).to_be_visible()
    expect(page.locator("#phone-row")).to_be_visible()
    page.fill("#phone", "123")
    page.click("#signin-btn")
    expect(page.get_by_text("That mobile number does not look right")).to_be_visible()
    page.fill("#phone", "98765 43210")
    page.click("#signin-btn")
    expect(page.locator("#login-state")).to_contain_text("Signed in as Asha Patel")
    assert row(db)[0] == "+919876543210"  # stored normalised, whatever way it was typed


def test_login_form_has_no_phone_field(page, site, db):
    fake_supabase(page, site)
    page.goto(f"{site.url}/profile.html?api={site.url}")
    expect(page.locator("#auth-form")).to_be_visible()
    expect(page.locator("#phone-row")).to_be_hidden()


def test_profile_page_saves_everything_and_remembers_it(page, site, db):
    sign_up(page, site)
    expect(page.locator("#pf-phone")).to_have_value("+919876543210")  # from sign-up
    page.fill("#pf-dob", "1990-04-12")
    page.fill("#pf-address", "12 Lake Road, Pune 411001")
    page.fill("#pf-ec-name", "Ravi Kumar")
    page.fill("#pf-ec-phone", "91234 56789")
    page.get_by_role("button", name="Save profile").click()
    expect(page.locator("#profile-saved")).to_contain_text(
        "Profile saved. It is complete."
    )
    page.reload()
    expect(page.locator("#pf-ec-phone")).to_have_value("+919123456789")
    expect(page.locator("#pf-dob")).to_have_value("1990-04-12")
    expect(page.locator("#pf-address")).to_have_value("12 Lake Road, Pune 411001")
    expect(page.locator("#pf-ec-name")).to_have_value("Ravi Kumar")
    assert row(db)[1:] == (
        __import__("datetime").date(1990, 4, 12),
        "12 Lake Road, Pune 411001",
        "Ravi Kumar",
        "+919123456789",
    )


def test_a_partial_save_says_what_is_still_missing(page, site, db):
    sign_up(page, site)
    page.fill("#pf-address", "12 Lake Road")
    page.get_by_role("button", name="Save profile").click()
    expect(page.locator("#profile-saved")).to_contain_text(
        "Still to add: date of birth, emergency contact."
    )


def test_an_emergency_contact_needs_both_a_name_and_a_number(page, site, db):
    sign_up(page, site)
    page.fill("#pf-ec-name", "Ravi Kumar")
    page.get_by_role("button", name="Save profile").click()
    expect(
        page.get_by_text("Please give both the name and the mobile number")
    ).to_be_visible()
    assert row(db)[3] is None  # nothing saved


def test_bad_values_are_explained_by_the_server(page, site, db):
    sign_up(page, site)
    page.fill("#pf-ec-name", "Ravi")
    page.fill("#pf-ec-phone", "12345")
    page.get_by_role("button", name="Save profile").click()
    expect(
        page.get_by_text("emergency contact's mobile number does not look right")
    ).to_be_visible()


def test_nudge_shows_until_the_profile_is_complete_and_leads_to_it(page, site, db):
    sign_up(page, site, path="find-doctor.html")
    nudge = page.locator("#profile-nudge")
    expect(nudge).to_contain_text("Your profile is incomplete")
    nudge.get_by_role("link").click()
    expect(page).to_have_url(re.compile(r"/profile\.html"))
    expect(page.locator("#pf-phone")).to_have_value(
        "+919876543210"
    )  # still signed in, no second login
    page.fill("#pf-dob", "1990-04-12")
    page.fill("#pf-address", "12 Lake Road")
    page.fill("#pf-ec-name", "Ravi Kumar")
    page.fill("#pf-ec-phone", "9123456789")
    page.get_by_role("button", name="Save profile").click()
    expect(page.locator("#profile-saved")).to_contain_text("complete")
    page.goto(f"{site.url}/find-doctor.html?api={site.url}")
    expect(page.locator("#login-state")).to_contain_text("Signed in as Asha Patel")
    expect(page.locator("#profile-nudge")).to_have_count(0)


def test_my_profile_is_in_the_nav_of_every_patient_page(browser, site):
    context = browser.new_context()
    page = context.new_page()
    for name in ("index.html", "find-doctor.html", "my-records.html", "profile.html"):
        page.goto(f"{site.url}/{name}")
        link = page.locator("header.site").get_by_role("link", name="My profile")
        expect(link).to_be_visible()
        assert link.get_attribute("href").startswith("profile.html")
    context.close()


def test_another_account_never_sees_my_profile(page, site, db, browser):
    sign_up(page, site)
    page.fill("#pf-address", "12 Lake Road")
    page.get_by_role("button", name="Save profile").click()
    expect(page.locator("#profile-saved")).to_be_visible()
    other = browser.new_context().new_page()
    sign_up(other, site, name="Ben Rao", phone="91234 56780", email="ben@example.test")
    expect(other.locator("#pf-phone")).to_have_value("+919123456780")
    expect(other.locator("#pf-address")).to_have_value("")
    other.context.close()


# ---- the front desk ----


def make_patient(db, name, phone, ec_name=None, ec_phone=None):
    return db.execute(
        "insert into patient (name, phone, emergency_contact_name, emergency_contact_phone, synthetic)"
        " values (%s, %s, %s, %s, true) returning patient_id",
        (name, phone, ec_name, ec_phone),
    ).fetchone()[0]


def staff_sign_in(page: Page, site) -> None:
    add_account(site, "meena@example.test", "Meena Desk", role="front_desk")
    fake_supabase(page, site)
    page.goto(f"{site.url}/front-desk.html?api={site.url}")
    page.fill("#email", "meena@example.test")
    page.fill("#password", "a-long-test-password")
    page.click("#signin-btn")


def test_desk_cards_show_who_to_call_or_say_there_is_nobody(page, site, db):
    from services.scheduling.repo import PgRepo

    repo = PgRepo()
    a = make_patient(
        db, "Desk Test Reachable", "+919876543210", "Ravi Kumar", "+919123456789"
    )
    b = make_patient(db, "Desk Test Unreachable", None)
    repo.create_desk_ticket(
        kind="emergency",
        patient_id=str(a),
        reason="chest_pain",
        session_id=uuid.uuid4().hex,
        trace_id="t",
    )
    repo.create_desk_ticket(
        kind="front_desk",
        patient_id=str(a),
        reason="low_confidence",
        session_id=uuid.uuid4().hex,
        trace_id="t",
    )
    repo.create_desk_ticket(
        kind="emergency",
        patient_id=str(b),
        reason="chest_pain",
        session_id=uuid.uuid4().hex,
        trace_id="t",
    )
    staff_sign_in(page, site)
    expect(page.locator(".ticket")).to_have_count(3)
    reachable = page.locator(".ticket-emergency", has_text="Desk Test Reachable")
    expect(reachable.get_by_role("link", name="+919876543210")).to_have_attribute(
        "href", "tel:+919876543210"
    )
    expect(reachable).to_contain_text("Emergency contact: Ravi Kumar")
    expect(reachable.get_by_role("link", name="+919123456789")).to_have_attribute(
        "href", "tel:+919123456789"
    )
    plain = page.locator(".ticket-front_desk", has_text="Desk Test Reachable")
    expect(plain.get_by_role("link", name="+919876543210")).to_be_visible()
    expect(plain).not_to_contain_text("Emergency contact")  # only on emergencies
    nobody = page.locator(".ticket-emergency", has_text="Desk Test Unreachable")
    expect(nobody).to_contain_text("No phone number on file")
    expect(nobody).to_contain_text("No emergency contact on file")


def test_a_patient_who_signs_up_and_has_an_emergency_is_callable_from_the_desk(
    page, site, db, browser
):
    patient = browser.new_context().new_page()
    sign_up(patient, site, path="profile.html")
    patient.fill("#pf-ec-name", "Ravi Kumar")
    patient.fill("#pf-ec-phone", "91234 56789")
    patient.fill("#pf-address", "12 Lake Road, Pune")
    patient.fill("#pf-dob", "1990-04-12")
    patient.get_by_role("button", name="Save profile").click()
    expect(patient.locator("#profile-saved")).to_be_visible()
    patient.goto(f"{site.url}/find-doctor.html?api={site.url}")
    patient.fill("#symptoms", "crushing chest pain spreading to my left arm")
    patient.click("#send")
    expect(patient.locator("section.emergency")).to_be_visible(timeout=15_000)

    staff_sign_in(page, site)
    card = page.locator(".ticket-emergency")
    expect(card).to_contain_text("Asha Patel", timeout=15_000)
    expect(card.get_by_role("link", name="+919876543210")).to_have_attribute(
        "href", "tel:+919876543210"
    )
    expect(card).to_contain_text("Emergency contact: Ravi Kumar")
    page_text = page.content()
    assert (
        "Lake Road" not in page_text and "1990-04-12" not in page_text
    )  # the desk never gets these
    patient.context.close()
