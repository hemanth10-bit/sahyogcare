"""Theme and layout (presentation only): dark mode follows the system and can be toggled and remembered,
motion is off for people who ask, and no page scrolls sideways on a small phone.

Uses only static pages, so it needs no database and no login."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect


@pytest.fixture(scope="module")
def site(serve):
    from api.app import create_app

    yield serve(create_app())


def new_page(browser, site, **ctx):
    context = browser.new_context(**ctx)
    page = context.new_page()
    page.goto(f"{site}/index.html")
    return context, page


def test_follows_the_system_dark_setting(browser, site):
    context, page = new_page(browser, site, color_scheme="dark")
    assert page.evaluate("document.documentElement.classList.contains('dark')")
    expect(page.get_by_role("button", name="Switch to light mode")).to_be_visible()
    context.close()
    context, page = new_page(browser, site, color_scheme="light")
    assert not page.evaluate("document.documentElement.classList.contains('dark')")
    context.close()


def test_toggle_switches_theme_and_is_remembered_across_reloads(browser, site):
    context, page = new_page(browser, site, color_scheme="light")
    toggle = page.get_by_role("button", name="Switch to dark mode")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    bg_light = page.evaluate("getComputedStyle(document.body).backgroundColor")
    toggle.click()
    expect(page.get_by_role("button", name="Switch to light mode")).to_have_attribute(
        "aria-pressed", "true"
    )
    assert page.evaluate("document.documentElement.classList.contains('dark')")
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") != bg_light
    page.reload()  # the system still says light; the stored choice wins, before first paint
    assert page.evaluate("document.documentElement.classList.contains('dark')")
    page.get_by_role("button", name="Switch to light mode").click()
    page.reload()
    assert not page.evaluate("document.documentElement.classList.contains('dark')")
    context.close()


def test_page_works_when_storage_is_blocked(browser, site):
    context = browser.new_context(color_scheme="light")
    context.add_init_script(
        "Object.defineProperty(window, 'localStorage', {get() { throw new Error('blocked'); }});"
    )
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{site}/index.html")
    page.get_by_role(
        "button", name="Switch to dark mode"
    ).click()  # works for this visit, just not remembered
    assert page.evaluate("document.documentElement.classList.contains('dark')")
    assert not errors
    context.close()


def test_motion_is_off_when_the_person_asks(browser, site):
    animated = (
        "getComputedStyle(document.querySelector('.home-links a.card')).animationName"
    )
    context, page = new_page(browser, site)
    assert page.evaluate(animated) == "rise"  # a short entrance, on by default
    context.close()
    context, page = new_page(browser, site, reduced_motion="reduce")
    assert page.evaluate(animated) == "none"
    context.close()


@pytest.mark.parametrize(
    "name", ["index.html", "find-doctor.html", "my-records.html", "front-desk.html"]
)
def test_no_sideways_scroll_on_a_small_phone(browser, site, name):
    context = browser.new_context(viewport={"width": 320, "height": 640})
    page = context.new_page()
    page.goto(f"{site}/{name}?mock=1")
    page.wait_for_timeout(300)
    assert page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )
    context.close()


@pytest.mark.parametrize(
    "name", ["index.html", "find-doctor.html", "my-records.html", "front-desk.html"]
)
def test_there_is_no_demo_banner_on_any_page(browser, site, name):
    context = browser.new_context()
    page = context.new_page()
    page.goto(f"{site}/{name}")
    expect(page.get_by_text("Synthetic demo data, not medical advice.")).to_have_count(
        0
    )
    expect(page.locator(".banner")).to_have_count(0)
    expect(
        page.get_by_text("All people and data are synthetic")
    ).to_be_visible()  # the footer disclaimer stays
    context.close()


@pytest.mark.parametrize("name", ["index.html", "find-doctor.html", "my-records.html"])
def test_mock_mode_is_still_labelled_but_normal_mode_is_not(browser, site, name):
    context = browser.new_context()
    page = context.new_page()
    page.goto(f"{site}/{name}?mock=1")
    expect(page.get_by_text("Canned demo responses")).to_be_visible()
    page.goto(f"{site}/{name}?mock=0")
    expect(page.get_by_text("Canned demo responses")).to_be_hidden()
    context.close()


@pytest.mark.parametrize("name", ["index.html", "find-doctor.html", "my-records.html"])
def test_admin_login_button_is_in_the_header_of_every_patient_page(browser, site, name):
    context = browser.new_context()
    page = context.new_page()
    page.goto(f"{site}/{name}")
    link = page.locator("header.site").get_by_role("link", name="Admin Login")
    expect(link).to_be_visible()
    assert link.get_attribute("href").startswith("front-desk.html")
    context.close()


def test_the_staff_page_links_back_to_the_patient_portal_and_has_no_admin_login(
    browser, site
):
    context = browser.new_context()
    page = context.new_page()
    page.goto(f"{site}/front-desk.html")
    expect(page.get_by_role("link", name="Patient portal")).to_be_visible()
    expect(page.get_by_role("link", name="Admin Login")).to_have_count(0)
    context.close()


@pytest.mark.parametrize(
    "name",
    [
        "index.html",
        "find-doctor.html",
        "my-records.html",
        "profile.html",
        "front-desk.html",
    ],
)
def test_the_logo_is_in_the_header_loads_and_links_home(browser, site, name):
    context = browser.new_context()
    page = context.new_page()
    page.goto(f"{site}/{name}")
    logo = page.locator("header.site a.brand img.logo")
    expect(logo).to_be_visible()
    expect(logo).to_have_attribute("alt", "Sahyog")
    assert page.evaluate(
        "(() => { const i = document.querySelector('img.logo'); return i.complete && i.naturalWidth > 0; })()"
    )
    assert (
        page.locator("header.site a.brand")
        .get_attribute("href")
        .startswith("index.html")
    )
    expect(
        page.get_by_role("link", name="Sahyog Care Companion")
    ).to_be_visible()  # accessible name: logo alt + text
    context.close()


def test_the_logo_file_is_small_and_transparent():
    # the supplied original was 1 MB on a white box; a heavy or opaque file would hurt slow networks and the dark theme
    import pathlib
    import struct

    path = pathlib.Path(__file__).resolve().parents[1] / "logo.png"
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height, _bit_depth, color_type = struct.unpack(">IIBB", data[16:26])
    assert color_type == 6, "logo.png must have an alpha channel (RGBA)"
    assert len(data) < 60_000, (
        f"logo.png is {len(data)} bytes; regenerate with ui/tools/make_logo.py"
    )
    assert 4 < width / height < 6  # the cropped wordmark, not the padded original


def test_the_removed_intro_texts_stay_removed(browser, site):
    context = browser.new_context()
    page = context.new_page()
    page.goto(f"{site}/index.html")
    expect(page.get_by_text("Try without a server")).to_have_count(0)
    page.goto(f"{site}/front-desk.html")
    expect(page.get_by_text("People the assistant could not help alone")).to_have_count(
        0
    )
    context.close()
