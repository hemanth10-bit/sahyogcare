"""My appointments page, in a real browser: a signed-in patient sees their own bookings and nobody else's."""

from __future__ import annotations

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
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        yield c
        c.execute("delete from appointment")
        c.execute("delete from patient where name like 'Desk Test %'")
    purge_accounts()


def sign_in(page: Page, site, email: str) -> None:
    fake_supabase(page, site)
    page.goto(f"{site.url}/my-appointments.html?api={site.url}")
    page.fill("#email", email)
    page.fill("#password", "a-long-test-password")
    page.click("#signin-btn")


def book_for(db, name: str, nth: int = 0):
    from services.scheduling.repo import PgRepo

    pid = db.execute(
        "select patient_id from patient where name = %s", (name,)
    ).fetchone()[0]
    slot = db.execute(
        """select sl.slot_id from slot sl where sl.starts_at > now() + interval '2 days' and sl.capacity > 0
           and not exists (select 1 from appointment a where a.slot_id = sl.slot_id) order by sl.starts_at offset %s limit 1""",
        (nth,),
    ).fetchone()[0]
    return PgRepo().book(
        patient_id=str(pid),
        slot_id=str(slot),
        idempotency_key=uuid.uuid4().hex,
        trace_id="t",
    )


def test_shows_my_upcoming_booking_and_not_someone_elses(page, site, db):
    add_account(site, "asha@example.test", "Desk Test Asha")
    add_account(site, "ravi@example.test", "Desk Test Ravi")
    # Ravi signs in first so his patient row exists, then books; Asha must not see it.
    sign_in(page, site, "ravi@example.test")
    expect(page.locator("#upcoming-list")).to_contain_text(
        "You have no upcoming appointments"
    )
    book_for(db, "Desk Test Ravi")
    page.reload()
    expect(page.locator("#upcoming-list .booking")).to_have_count(1)
    expect(page.locator("#upcoming-list .booking")).to_contain_text("Booked")

    page.evaluate("sessionStorage.clear()")
    sign_in(page, site, "asha@example.test")
    expect(page.locator("#login-state")).to_contain_text("Desk Test Asha")
    expect(page.locator("#upcoming-list")).to_contain_text(
        "You have no upcoming appointments"
    )
    expect(page.locator(".booking")).to_have_count(0)


def test_a_cancelled_booking_moves_to_past(page, site, db):
    add_account(site, "asha@example.test", "Desk Test Asha")
    sign_in(page, site, "asha@example.test")
    expect(page.locator("#login-state")).to_contain_text("Desk Test Asha")
    book_for(db, "Desk Test Asha")
    db.execute("update appointment set status = 'cancelled'")
    page.reload()
    expect(page.locator("#past-list .booking")).to_have_count(1)
    expect(page.locator("#past-list")).to_contain_text("Cancelled")
    expect(page.locator("#upcoming-list")).to_contain_text(
        "You have no upcoming appointments"
    )


def test_nav_has_the_link_on_every_patient_page(page, site):
    fake_supabase(page, site)
    for p in ("index", "find-doctor", "my-records", "profile", "my-appointments"):
        page.goto(f"{site.url}/{p}.html?api={site.url}")
        expect(page.get_by_role("link", name="My appointments")).to_be_visible()
