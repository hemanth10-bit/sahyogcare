"""Patient asks for the front desk, staff choose a doctor and a time from the card and book (real browsers)."""

from __future__ import annotations

import json
import os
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


def sign_up_patient(
    page: Page, site, name="Asha Patel", email="asha@example.test"
) -> None:
    fake_supabase(page, site)
    page.goto(f"{site.url}/find-doctor.html?api={site.url}")
    page.click("#toggle-mode")
    page.fill("#fullname", name)
    page.fill("#phone", "98765 43210")
    page.fill("#email", email)
    page.fill("#password", "a-long-test-password")
    page.click("#signin-btn")
    expect(page.locator("#login-state")).to_contain_text(f"Signed in as {name}")


def ask_something_vague(page: Page) -> None:
    page.fill("#symptoms", "I don't feel well")
    page.click("#send")
    expect(page.get_by_role("button", name="Talk to the front desk")).to_be_visible(
        timeout=15_000
    )


def staff_sign_in(page: Page, site) -> None:
    add_account(site, "meena@example.test", "Meena Desk", role="front_desk")
    fake_supabase(page, site)
    page.goto(f"{site.url}/front-desk.html?api={site.url}")
    page.fill("#email", "meena@example.test")
    page.fill("#password", "a-long-test-password")
    page.click("#signin-btn")


def queue_card(
    db, name="Desk Test Booker", reason="patient_requested", kind="front_desk"
):
    from services.scheduling.repo import PgRepo

    pid = db.execute(
        "insert into patient (name, phone, synthetic) values (%s, '+919876543210', true) returning patient_id",
        (name,),
    ).fetchone()[0]
    PgRepo().create_desk_ticket(
        kind=kind,
        patient_id=str(pid),
        reason=reason,
        session_id=uuid.uuid4().hex,
        trace_id="t",
    )
    return pid


def test_tapping_talk_to_the_front_desk_really_queues_a_card(page, site, db):
    sign_up_patient(page, site)
    ask_something_vague(page)
    page.get_by_role("button", name="Talk to the front desk").click()
    expect(page.get_by_text("The front desk has your request")).to_be_visible()
    rows = db.execute("select kind, reason, status from desk_ticket").fetchall()
    assert rows == [("front_desk", "patient_requested", "open")]


def test_if_the_request_fails_the_patient_is_not_told_help_is_coming(page, site, db):
    sign_up_patient(page, site)
    ask_something_vague(page)
    page.route(
        "**/w1/handoff",
        lambda route: route.fulfill(
            status=500,
            content_type="application/json",
            body=json.dumps(
                {
                    "error": {
                        "code": "internal_error",
                        "message": "We could not reach the front desk just now. Please try again, or call the hospital.",
                        "trace_id": "x",
                    }
                }
            ),
        ),
    )
    page.get_by_role("button", name="Talk to the front desk").click()
    expect(
        page.get_by_text("We could not reach the front desk just now")
    ).to_be_visible()
    expect(page.get_by_text("The front desk has your request")).to_have_count(0)
    expect(
        page.get_by_role("button", name="Talk to the front desk")
    ).to_be_enabled()  # they can try again
    # the 500 above was injected on purpose; the shared no-server-errors check is for accidents
    page.bad_responses.clear()
    assert db.execute("select count(*) from desk_ticket").fetchone()[0] == 0


def test_card_titles_say_why_the_patient_is_here_and_only_requests_can_be_booked(
    page, site, db
):
    queue_card(db, "Desk Test Asked", reason="patient_requested")
    queue_card(db, "Desk Test NoDoctor", reason="no_doctors")
    queue_card(db, "Desk Test Unsure", reason="low_confidence")
    queue_card(db, "Desk Test Emergency", reason="chest_pain", kind="emergency")
    staff_sign_in(page, site)
    asked = page.locator(".ticket", has_text="Desk Test Asked")
    expect(asked).to_contain_text("The patient asked to talk to the front desk")
    expect(page.locator(".ticket", has_text="Desk Test NoDoctor")).to_contain_text(
        "No doctor was free"
    )
    expect(page.locator(".ticket", has_text="Desk Test Unsure")).to_contain_text(
        "The assistant could not choose a doctor"
    )
    for name in ("Asked", "NoDoctor", "Unsure"):
        expect(
            page.locator(".ticket", has_text=f"Desk Test {name}").get_by_role(
                "button", name="Book an appointment"
            )
        ).to_be_visible()
    emergency = page.locator(".ticket-emergency", has_text="Desk Test Emergency")
    expect(emergency.get_by_role("button", name="Book an appointment")).to_have_count(
        0
    )  # a call, not a booking


def test_staff_choose_a_doctor_and_a_time_and_book_from_the_card(page, site, db):
    pid = queue_card(db)
    staff_sign_in(page, site)
    page.locator(".ticket").get_by_role("button", name="Book an appointment").click()
    dialog = page.get_by_role("dialog")
    expect(
        dialog.get_by_role("heading", name="Book an appointment for Desk Test Booker")
    ).to_be_visible()
    expect(
        dialog.get_by_role("link", name="+919876543210")
    ).to_be_visible()  # to call while agreeing a time
    expect(dialog.locator(".doctor")).to_have_count(
        0
    )  # nothing until a specialty is chosen
    dialog.get_by_label("Specialty").select_option(label="dermatology")
    doctors = dialog.locator(".doctor")
    expect(doctors.first).to_be_visible()
    assert doctors.count() >= 1
    first = doctors.first
    doctor_name = first.locator("strong").inner_text()
    slot_buttons = first.get_by_role("button")
    assert 1 <= slot_buttons.count() <= 6
    slot_buttons.first.click()
    expect(dialog).to_contain_text(f"Book {doctor_name}")
    expect(dialog).to_contain_text("for Desk Test Booker?")
    dialog.get_by_role("button", name="Back").click()  # backing out books nothing
    expect(dialog.locator(".doctor").first).to_be_visible()
    assert (
        db.execute(
            "select count(*) from appointment where patient_id = %s", (pid,)
        ).fetchone()[0]
        == 0
    )
    dialog.locator(".doctor").first.get_by_role("button").first.click()
    dialog.get_by_role("button", name="Yes, book it").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.get_by_text("Nothing waiting.")).to_be_visible()  # the card is closed
    booking = page.locator(".booking", has_text="Desk Test Booker")
    expect(booking).to_contain_text("booked")
    expect(booking).to_contain_text(doctor_name)
    assert (
        db.execute(
            "select status from appointment where patient_id = %s", (pid,)
        ).fetchone()[0]
        == "booked"
    )
    assert db.execute("select status from desk_ticket").fetchone()[0] == "resolved"


def test_a_slot_that_just_filled_up_is_explained_and_the_card_stays_open(
    page, site, db
):
    queue_card(db)
    staff_sign_in(page, site)
    page.route(
        "**/desk/tickets/*/book",
        lambda route: route.fulfill(
            status=409,
            content_type="application/json",
            body=json.dumps(
                {
                    "error": {
                        "code": "conflict",
                        "message": "That slot is full.",
                        "trace_id": "x",
                    }
                }
            ),
        ),
    )
    page.locator(".ticket").get_by_role("button", name="Book an appointment").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Specialty").select_option(label="dermatology")
    dialog.locator(".doctor").first.get_by_role("button").first.click()
    dialog.get_by_role("button", name="Yes, book it").click()
    expect(dialog.get_by_text("That slot is full.")).to_be_visible()
    # the refreshed times are offered again, so they can pick another
    expect(dialog.locator(".doctor").first).to_be_visible()
    assert db.execute("select status from desk_ticket").fetchone()[0] == "open"


def test_a_specialty_with_no_free_times_says_so(page, site, db):
    queue_card(db)
    staff_sign_in(page, site)
    page.route(
        "**/desk/tickets/*/availability*",
        lambda route: route.fulfill(
            content_type="application/json", body=json.dumps({"doctors": []})
        ),
    )
    page.locator(".ticket").get_by_role("button", name="Book an appointment").click()
    page.get_by_role("dialog").get_by_label("Specialty").select_option(
        label="dermatology"
    )
    expect(page.get_by_role("dialog")).to_contain_text(
        "No free times for this specialty."
    )


def test_from_the_patients_tap_to_a_booked_appointment_across_two_browsers(
    page, site, db, browser
):
    patient = browser.new_context().new_page()
    sign_up_patient(patient, site)
    ask_something_vague(patient)
    patient.get_by_role("button", name="Talk to the front desk").click()
    expect(patient.get_by_text("The front desk has your request")).to_be_visible()

    staff_sign_in(page, site)
    card = page.locator(".ticket", has_text="Asha Patel")
    expect(card).to_contain_text(
        "The patient asked to talk to the front desk", timeout=15_000
    )
    expect(
        card.get_by_role("link", name="+919876543210")
    ).to_be_visible()  # the number they gave at sign-up
    card.get_by_role("button", name="Book an appointment").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_label("Specialty").select_option(label="general medicine")
    dialog.locator(".doctor").first.get_by_role("button").first.click()
    dialog.get_by_role("button", name="Yes, book it").click()
    expect(page.locator(".booking", has_text="Asha Patel")).to_contain_text(
        "booked", timeout=15_000
    )
    owner = db.execute(
        "select p.name from appointment a join patient p on p.patient_id = a.patient_id"
    ).fetchall()
    assert owner == [
        ("Asha Patel",)
    ]  # booked for the patient, not for the staff member
    patient.context.close()
