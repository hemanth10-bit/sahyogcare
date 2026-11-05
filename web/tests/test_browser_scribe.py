"""Doctor, pharmacy and patient pages for the scribe (ADR-20), in real browsers: sign-in per role, the note flow,
and what each person can see."""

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

TEXT = "Sore throat and fever for three days. Assessment: tonsillitis. Plan: paracetamol 500 milligram three times a day for five days."


@pytest.fixture(scope="module")
def site(serve):
    with supabase_site(serve) as s:
        yield s


@pytest.fixture
def db(site):
    reset_site(site)
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        c.execute("update medicine_stock set qty = 300, as_of = now()")
        yield c
    purge_accounts()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as c:
        c.execute("delete from patient where name like 'Desk Test %'")


@pytest.fixture
def new_page(browser, site):
    ctxs = []

    def make() -> Page:
        ctx = browser.new_context()  # a separate context per person: sessions never mix
        ctxs.append(ctx)
        pg = ctx.new_page()
        pg.js_errors, pg.bad = [], []
        pg.on("pageerror", lambda e: pg.js_errors.append(str(e)))
        pg.on(
            "response",
            lambda r: r.status >= 500 and pg.bad.append(f"{r.status} {r.url}"),
        )
        return pg

    yield make
    for c in ctxs:
        c.close()


def sign_in(pg: Page, site, email: str, path: str) -> None:
    fake_supabase(pg, site)
    pg.goto(f"{site.url}/{path}?api={site.url}")
    pg.fill("#email", email)
    pg.fill("#password", "a-long-test-password")
    pg.click("#signin-btn")


def make_booking(db, name):
    from services.scheduling.repo import PgRepo

    pid = db.execute(
        "select patient_id from patient where name = %s", (name,)
    ).fetchone()[0]
    slot = db.execute(
        """select sl.slot_id, sl.doctor_id from slot sl where sl.starts_at > now() + interval '2 days' and sl.capacity > 0
           and not exists (select 1 from appointment a where a.slot_id = sl.slot_id) order by sl.starts_at limit 1"""
    ).fetchone()
    PgRepo().book(
        patient_id=str(pid),
        slot_id=str(slot[0]),
        idempotency_key=uuid.uuid4().hex,
        trace_id="t",
    )
    return str(slot[1])


def doctor_flow(site, db, new_page, text=TEXT):
    """Patient signs in once (creating their row), gets a booking; the linked doctor opens the note and drafts it."""
    add_account(site, "asha@example.test", "Desk Test Asha")
    patient = new_page()
    sign_in(patient, site, "asha@example.test", "my-appointments.html")
    expect(patient.locator("#login-state")).to_contain_text("Desk Test Asha")
    doc_id = make_booking(db, "Desk Test Asha")
    add_account(site, "rao@example.test", "Dr Rao", role="doctor", doctor_id=doc_id)
    doctor = new_page()
    sign_in(doctor, site, "rao@example.test", "doctor.html")
    expect(doctor.locator("#login-state")).to_contain_text("Dr Rao")
    doctor.get_by_role("button", name="Start note").click()
    doctor.fill("#transcript", text)
    doctor.click("#make-draft")
    expect(doctor.locator("#note-state")).to_contain_text("Draft, version 1")
    return patient, doctor


def test_doctor_drafts_signs_then_pharmacy_dispenses_and_patient_reads(
    site, db, new_page
):
    patient, doctor = doctor_flow(site, db, new_page)
    line = doctor.locator(".med-line")
    expect(line).to_have_count(1)
    expect(line).to_contain_text("paracetamol")
    expect(line).to_contain_text("In stock")
    # S5: while it is a draft, the patient sees no note
    patient.goto(f"{site.url}/my-appointments.html?api={site.url}")
    expect(patient.locator("#visits-list")).to_contain_text(
        "No notes from your doctor yet"
    )

    doctor.click("#sign-btn")
    expect(doctor.locator("#note-state")).to_contain_text("Signed, version 1")
    expect(doctor.locator("#sign-btn")).to_have_count(0)

    add_account(site, "imran@example.test", "Imran Pharmacy", role="pharmacist")
    pharm = new_page()
    sign_in(pharm, site, "imran@example.test", "pharmacy.html")
    card = pharm.locator("[data-rx]")
    expect(card).to_have_count(1)
    expect(card).to_contain_text("paracetamol 500 mg")
    expect(card).to_contain_text("Desk Test Asha")
    expect(card).not_to_contain_text(
        "tonsillitis"
    )  # prescription lines only, never the note
    card.get_by_role("button", name="Dispensed").click()
    expect(pharm.locator("#rx-empty")).to_be_visible()

    patient.reload()
    visit = patient.locator("#visits-list .visit")
    expect(visit).to_have_count(1)
    expect(visit).to_contain_text("tonsillitis")
    expect(visit).to_contain_text("Given by the pharmacy")
    for pg in (patient, doctor, pharm):
        assert not pg.js_errors and not pg.bad


def test_a_class_of_medicine_must_be_named_before_signing(site, db, new_page):
    _, doctor = doctor_flow(
        site, db, new_page, text="Review. Plan: an antibiotic for five days."
    )
    expect(doctor.locator(".med-line")).to_contain_text("[doctor to specify]")
    doctor.click("#sign-btn")
    expect(doctor.locator(".error")).to_contain_text("doctor to specify")
    assert db.execute("select count(*) from prescription").fetchone()[0] == 0
    doctor.locator(".med-line input[aria-label='Medicine (generic name)']").fill(
        "Amoxicillin"
    )
    doctor.click("#sign-btn")
    expect(doctor.locator("#note-state")).to_contain_text("Signed")


def test_each_staff_account_only_gets_its_own_page(site, db, new_page):
    add_account(
        site, "rao@example.test", "Dr Rao", role="doctor", doctor_id=str(uuid.uuid4())
    )
    add_account(site, "imran@example.test", "Imran Pharmacy", role="pharmacist")
    add_account(site, "meena@example.test", "Meena Desk", role="front_desk")
    cases = [
        ("imran@example.test", "doctor.html", "This account is not doctor staff."),
        ("rao@example.test", "pharmacy.html", "This account is not pharmacy staff."),
        (
            "rao@example.test",
            "front-desk.html",
            "This account is not front desk staff.",
        ),
        ("meena@example.test", "doctor.html", "This account is not doctor staff."),
    ]
    for email, path, msg in cases:
        pg = new_page()
        sign_in(pg, site, email, path)
        expect(pg.locator("#role-notice")).to_have_text(msg)
        expect(pg.locator("#app")).to_be_hidden()
    pg = new_page()  # a staff account on a patient page is sent to its own page
    sign_in(pg, site, "rao@example.test", "find-doctor.html")
    expect(pg.locator("#role-notice")).to_contain_text("Open the doctor page.")


def test_login_links_lead_to_the_doctor_and_pharmacy_pages(site, db, new_page):
    pg = new_page()
    fake_supabase(pg, site)
    pg.goto(f"{site.url}/index.html?api={site.url}")
    pg.get_by_role("link", name="Doctor Login").click()
    expect(pg.get_by_role("heading", name="Doctor", exact=True)).to_be_visible()
    expect(pg.locator("#email")).to_be_visible()
    pg.go_back()
    pg.get_by_role("link", name="Pharmacy Login").click()
    expect(pg.get_by_role("heading", name="Pharmacy", exact=True)).to_be_visible()
    expect(pg.locator("#email")).to_be_visible()
