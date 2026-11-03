"""The front desk page in a headless browser (PRD E2-3, ADR-17): staff only, live queue, overrides.

Same fake Supabase as test_browser_auth: accounts are made by the test (staff carry the role in
app_metadata, as an admin would set it), and the API verifies tokens against the in-process fake."""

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

SECRET = "zebra-quartz-77"  # typed by a patient; must never reach the desk


@pytest.fixture(scope="module")
def site(serve):
    with supabase_site(serve) as s:
        yield s


@pytest.fixture
def db(site):
    reset_site(site)
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        yield c
        c.execute("delete from desk_ticket")
        c.execute("delete from appointment")
    purge_accounts()


def staff(site, email="meena@example.test"):
    return add_account(site, email, "Meena Desk", role="front_desk")


def sign_in(page: Page, site, email: str, path: str = "front-desk.html") -> None:
    fake_supabase(page, site)
    page.goto(f"{site.url}/{path}?api={site.url}")
    page.fill("#email", email)
    page.fill("#password", "a-long-test-password")
    page.click("#signin-btn")


def patients(db):
    return [
        r
        for r in db.execute(
            "select patient_id, name from patient where synthetic order by name limit 2"
        )
    ]


def make_booking(db, patient_id):
    from services.scheduling.repo import PgRepo

    slot = db.execute(
        """select sl.slot_id from slot sl where sl.starts_at > now() + interval '2 days' and sl.capacity > 0
           and not exists (select 1 from appointment a where a.slot_id = sl.slot_id) order by sl.starts_at limit 1"""
    ).fetchone()[0]
    return PgRepo().book(
        patient_id=str(patient_id),
        slot_id=str(slot),
        idempotency_key=uuid.uuid4().hex,
        trace_id="t",
    )


def test_staff_see_escalations_and_bookings_and_can_mark_handled(page, site, db):
    from services.scheduling.repo import PgRepo

    (a, a_name), (b, b_name) = patients(db)
    PgRepo().create_desk_ticket(
        kind="emergency",
        patient_id=str(a),
        reason="chest_pain",
        session_id="e1",
        trace_id="t",
    )
    make_booking(db, b)
    sign_in(page, site, staff(site))
    expect(page.locator("#login-state")).to_contain_text("Signed in as Meena Desk")
    ticket = page.locator(".ticket-emergency")
    expect(ticket).to_contain_text("Emergency: call this patient now")
    expect(ticket).to_contain_text(a_name)
    expect(page.locator(".booking")).to_contain_text(b_name)
    ticket.get_by_role("button", name="Mark handled").click()
    expect(page.get_by_text("Nothing waiting.")).to_be_visible()
    assert db.execute("select status from desk_ticket").fetchone()[0] == "resolved"


def test_cancel_needs_a_second_click_and_then_frees_the_booking(page, site, db):
    (_, _), (b, _) = patients(db)
    make_booking(db, b)
    sign_in(page, site, staff(site))
    card = page.locator(".booking")
    expect(card).to_contain_text("booked")
    card.get_by_role("button", name="Cancel booking").click()
    card.get_by_role("button", name="Keep it").click()  # backing out changes nothing
    assert db.execute("select status from appointment").fetchone()[0] == "booked"
    card.get_by_role("button", name="Cancel booking").click()
    card.get_by_role("button", name="Yes, cancel it").click()
    expect(page.locator(".booking.status-cancelled")).to_be_visible()
    cancelled = page.locator(".booking.status-cancelled")
    expect(cancelled.get_by_role("button", name="Cancel booking")).to_have_count(
        0
    )  # no more actions on it
    expect(cancelled.get_by_role("button", name="Move to another time")).to_have_count(
        0
    )
    assert db.execute("select status from appointment").fetchone()[0] == "cancelled"


def test_move_a_booking_to_another_time(page, site, db):
    (_, _), (b, _) = patients(db)
    before = make_booking(db, b).slot_id
    sign_in(page, site, staff(site))
    with page.expect_response(lambda r: "/alternatives" in r.url):
        page.get_by_role("button", name="Move to another time").click()
    # the choices replace Cancel / Move once they have loaded; only then is the first button a time
    expect(page.get_by_role("button", name="Cancel booking")).to_have_count(0)
    with page.expect_response(lambda r: "/reassign" in r.url) as moved:
        page.locator(
            ".booking .row button.secondary"
        ).first.click()  # the first time offered
    assert moved.value.status == 200
    expect(page.locator(".booking")).to_contain_text("booked")
    now = str(db.execute("select slot_id from appointment").fetchone()[0])
    assert now != str(before)


def test_a_patient_account_cannot_use_the_desk_page(page, site, db):
    add_account(site, "asha@example.test", "Asha Patel")  # no role
    sign_in(page, site, "asha@example.test")
    expect(page.locator("#role-notice")).to_contain_text("not front desk staff")
    expect(page.locator("#app")).to_be_hidden()
    expect(page.locator(".ticket, .booking")).to_have_count(0)


def test_a_staff_account_is_sent_to_the_desk_not_the_patient_pages(page, site, db):
    sign_in(page, site, staff(site), path="find-doctor.html")
    expect(page.locator("#role-notice")).to_contain_text("staff account")
    expect(page.get_by_role("link", name="Open the front desk page.")).to_be_visible()
    expect(page.locator("#app")).to_be_hidden()
    assert (
        db.execute(
            "select count(*) from patient where auth_user_id is not null"
        ).fetchone()[0]
        == 0
    )


def test_a_patients_red_flag_reaches_the_desk_without_what_they_typed(
    page, site, db, browser
):
    add_account(site, "asha@example.test", "Asha Patel")
    patient_page = browser.new_context().new_page()
    sign_in(patient_page, site, "asha@example.test", path="find-doctor.html")
    expect(patient_page.locator("#login-state")).to_contain_text(
        "Signed in as Asha Patel"
    )
    patient_page.fill(
        "#symptoms", f"crushing chest pain spreading to my left arm, {SECRET}"
    )
    patient_page.click("#send")
    expect(patient_page.locator("section.emergency")).to_be_visible(timeout=15_000)

    sign_in(page, site, staff(site))
    ticket = page.locator(".ticket-emergency")
    expect(ticket).to_contain_text("Asha Patel", timeout=15_000)
    assert (
        SECRET not in page.content()
        and "chest pain" not in page.locator("#tickets").inner_text().lower()
    )
    patient_page.context.close()


def test_admin_login_button_leads_from_the_home_page_to_the_staff_dashboard(
    page, site, db
):
    from services.scheduling.repo import PgRepo

    (a, a_name), _ = patients(db)
    PgRepo().create_desk_ticket(
        kind="front_desk",
        patient_id=str(a),
        reason="low_confidence",
        session_id="x1",
        trace_id="t",
    )
    email = staff(site)
    fake_supabase(page, site)
    page.goto(f"{site.url}/index.html?api={site.url}")
    page.get_by_role("link", name="Admin Login").click()
    expect(page).to_have_url(re.compile(r"/front-desk\.html"))
    expect(page.get_by_role("heading", name="Staff log in")).to_be_visible()
    expect(page.locator("#patient")).to_have_count(
        0
    )  # not the patient portal's sign-in
    expect(
        page.locator("#toggle-mode")
    ).to_be_hidden()  # staff accounts are not made by sign-up
    expect(page.get_by_text("created by an administrator")).to_be_visible()
    expect(page.locator("#app")).to_be_hidden()  # nothing before signing in
    page.fill("#email", email)
    page.fill("#password", "a-long-test-password")
    page.click("#signin-btn")
    expect(page.get_by_role("heading", name="Needs a person (1)")).to_be_visible()
    expect(page.locator(".ticket")).to_contain_text(a_name)


def test_a_patient_who_uses_admin_login_still_gets_no_dashboard(page, site, db):
    add_account(site, "asha@example.test", "Asha Patel")  # no staff role
    fake_supabase(page, site)
    page.goto(f"{site.url}/index.html?api={site.url}")
    page.get_by_role("link", name="Admin Login").click()
    page.fill("#email", "asha@example.test")
    page.fill("#password", "a-long-test-password")
    page.click("#signin-btn")
    expect(page.locator("#role-notice")).to_contain_text("not front desk staff")
    expect(page.locator("#app")).to_be_hidden()
    expect(page.locator(".ticket, .booking")).to_have_count(0)


def test_hovering_an_emergency_card_keeps_its_red_edge(page, site, db):
    from services.scheduling.repo import PgRepo

    (a, _), _ = patients(db)
    PgRepo().create_desk_ticket(
        kind="emergency",
        patient_id=str(a),
        reason="chest_pain",
        session_id=uuid.uuid4().hex,
        trace_id="t",
    )
    sign_in(page, site, staff(site))
    card = page.locator(".ticket-emergency")
    expect(card).to_be_visible()
    page.mouse.move(0, 0)
    edge = lambda: card.evaluate("el => getComputedStyle(el).borderLeftColor")
    before = edge()
    card.hover()
    page.wait_for_timeout(300)  # past the colour transition
    assert edge() == before, "hover repainted the emergency edge"
