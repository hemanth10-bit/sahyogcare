"""Sign up, log in and out in a headless browser, with the app in `supabase` mode (ADR-16).

Supabase Auth itself is faked at the network layer (Playwright intercepts the browser's calls to it)
and in the API's token check, so this tests our pages and our API, not Supabase. The real service is
checked separately on the deployed site.
"""

from __future__ import annotations

import json
import pathlib

import pytest
from playwright.sync_api import Page, expect
from supabase_fakes import fake_supabase, purge_accounts, reset_site, supabase_site

ROOT = pathlib.Path(__file__).resolve().parents[2]
REPORTS = ROOT / "data" / "synthetic" / "reports"


@pytest.fixture(scope="module")
def site(serve):
    with supabase_site(serve) as s:
        yield s


@pytest.fixture(autouse=True)
def fresh_accounts(site):
    reset_site(site)
    yield
    purge_accounts()


def open_page(page: Page, site, name: str = "find-doctor.html") -> None:
    fake_supabase(page, site)
    page.goto(f"{site.url}/{name}?api={site.url}")


def sign_up(
    page: Page,
    site,
    email="asha@example.test",
    name="Asha Patel",
    page_name="find-doctor.html",
) -> None:
    open_page(page, site, page_name)
    page.click("#toggle-mode")
    page.fill("#fullname", name)
    page.fill("#phone", "98765 43210")
    page.fill("#email", email)
    page.fill("#password", "a-long-test-password")
    page.click("#signin-btn")


def log_in(
    page: Page, email="asha@example.test", password="a-long-test-password"
) -> None:
    page.fill("#email", email)
    page.fill("#password", password)
    page.click("#signin-btn")


def test_account_form_replaces_the_demo_patient_picker(page, site):
    open_page(page, site)
    expect(page.locator("#auth-form")).to_be_visible()
    expect(page.locator("#patient")).to_have_count(
        0
    )  # no way to pick a patient to impersonate
    expect(page.get_by_text("synthetic reports only")).to_be_visible()
    assert page.request.get(f"{site.url}/demo/patients").status == 404


def test_signup_without_confirmation_signs_in_and_finds_a_doctor(page, site):
    site.confirm_required = False
    sign_up(page, site)
    expect(page.locator("#login-state")).to_contain_text("Signed in as Asha Patel")
    page.fill(
        "#symptoms",
        "I have crushing chest pain spreading to my left arm and I am sweating",
    )
    page.click("#send")
    expect(page.locator("section.emergency")).to_be_visible(
        timeout=15_000
    )  # the API accepted the token


def test_signup_with_email_confirmation_asks_to_check_email_then_login_works(
    page, site
):
    sign_up(page, site)  # confirmation required: no session yet
    expect(
        page.get_by_text("We sent a confirmation link to asha@example.test")
    ).to_be_visible()
    expect(page.locator("#app")).to_be_hidden()
    log_in(page)  # before opening the link
    expect(page.get_by_text("Please confirm your email first")).to_be_visible()
    site.accounts["asha@example.test"]["confirmed"] = (
        True  # the user opens the emailed link
    )
    log_in(page)
    expect(page.locator("#login-state")).to_contain_text("Signed in as Asha Patel")


def test_wrong_password_is_explained(page, site):
    site.confirm_required = False
    sign_up(page, site)
    expect(page.locator("#login-state")).to_be_visible()
    page.evaluate("sessionStorage.clear()")
    open_page(page, site)
    log_in(page, password="not-the-password")
    expect(page.get_by_text("Email or password is wrong.")).to_be_visible()
    expect(page.locator("#app")).to_be_hidden()


def test_log_out_ends_the_session_and_reload_stays_logged_out(page, site):
    site.confirm_required = False
    sign_up(page, site)
    expect(page.locator("#login-state")).to_be_visible()
    page.click("#signout-btn")
    expect(page.locator("#auth-form")).to_be_visible()
    assert page.evaluate("sessionStorage.getItem('token')") is None
    page.reload()
    expect(page.locator("#auth-form")).to_be_visible()
    expect(page.locator("#app")).to_be_hidden()


def test_session_survives_page_changes_and_an_expired_token_is_refreshed(page, site):
    site.confirm_required = False
    sign_up(page, site)
    expect(page.locator("#login-state")).to_be_visible()
    # a second page in the same tab (on localhost the nav links drop ?api=, so go there directly)
    page.goto(f"{site.url}/my-records.html?api={site.url}")
    expect(page.locator("#login-state")).to_contain_text(
        "Signed in as Asha Patel"
    )  # no second login
    page.evaluate("sessionStorage.setItem('token', 'expired')")
    page.reload()  # /me answers 401, the page trades the refresh token for a new one and carries on
    expect(page.locator("#login-state")).to_contain_text("Signed in as Asha Patel")
    assert page.evaluate("sessionStorage.getItem('token')") == "tok-asha@example.test"


def test_another_account_cannot_see_my_records(page, site):
    site.confirm_required = False
    sign_up(
        page,
        site,
        email="asha@example.test",
        name="Asha Patel",
        page_name="my-records.html",
    )
    expect(page.locator("#login-state")).to_be_visible()
    page.set_input_files("#file", str(REPORTS / "p04_lab.pdf"))
    page.click("#upload-form button")
    expect(page.locator("#upload-status")).to_contain_text(
        "Ready to ask", timeout=20_000
    )
    page.fill("#question", "What was my hemoglobin in the laboratory report?")
    page.click("#ask-form button")
    expect(page.locator("#answer")).to_contain_text("11.5", timeout=20_000)
    page.click("#signout-btn")
    page.click("#toggle-mode")
    page.fill("#fullname", "Ben Rao")
    page.fill("#phone", "91234 56780")
    log_in(page, email="ben@example.test")
    expect(page.locator("#login-state")).to_contain_text("Signed in as Ben Rao")
    page.fill("#question", "What was my hemoglobin in the laboratory report?")
    page.click("#ask-form button")
    expect(page.locator("#answer")).to_be_visible(timeout=20_000)
    assert "11.5" not in page.locator("#answer").inner_text()


def test_missing_supabase_settings_say_so_instead_of_a_broken_form(page, site):
    page.route(
        f"{site.url}/config",
        lambda route: route.fulfill(
            content_type="application/json",
            body=json.dumps(
                {"auth_mode": "supabase", "supabase_url": "", "supabase_key": ""}
            ),
        ),
    )
    page.goto(f"{site.url}/find-doctor.html?api={site.url}")
    expect(page.get_by_text("Sign-in is not available yet")).to_be_visible()
    expect(page.locator("#auth-form")).to_have_count(0)
    expect(page.locator("#app")).to_be_hidden()


def test_signed_in_box_shows_only_who_the_profile_nudge_and_log_out(page, site):
    # a null role notice was passed straight to append(), which prints the word "null" beside Log out
    site.confirm_required = False
    sign_up(page, site)
    expect(page.locator("#login-state")).to_contain_text("Signed in as Asha Patel")
    lines = [
        ln.strip()
        for ln in page.locator("#login").inner_text().splitlines()
        if ln.strip()
    ]
    assert lines == [
        "Signed in",
        "Signed in as Asha Patel",
        "Your profile is incomplete. Add your emergency contact, address and date of birth.",
        "Log out",
    ]
