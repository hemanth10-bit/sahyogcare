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


# ---- the lobby photo behind the home page cards ----

HERO_TEXT = [
    "main.hero h1",
    "main.hero .lead",
    ".home-links a.card strong",
    ".home-links a.card",
]


def test_the_photo_files_are_small_webp():
    import pathlib

    web = pathlib.Path(__file__).resolve().parents[1]
    for name, limit in (("lobby.webp", 60_000), ("lobby-sm.webp", 30_000)):
        data = (web / name).read_bytes()
        assert data[:4] == b"RIFF" and data[8:12] == b"WEBP", f"{name} is not WebP"
        assert len(data) < limit, (
            f"{name} is {len(data)} bytes; regenerate with ui/tools/make_lobby.py"
        )


@pytest.mark.parametrize(
    "width,expected", [(1280, "lobby.webp"), (390, "lobby-sm.webp")]
)
def test_the_right_photo_loads_for_the_screen_size(browser, site, width, expected):
    context = browser.new_context(viewport={"width": width, "height": 800})
    page = context.new_page()
    page.goto(f"{site}/index.html")
    image = page.evaluate(
        "getComputedStyle(document.querySelector('main.hero'), '::before').backgroundImage"
    )
    assert expected in image
    served = page.request.get(f"{site}/{expected}")
    assert served.status == 200 and served.headers["content-type"] == "image/webp"
    context.close()


def _luminance(rgb):
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


TEXT_RGB = """selectors => selectors.map(s => {
  const color = getComputedStyle(document.querySelector(s)).color;   // may be oklch(): let the canvas convert it
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const ctx = cv.getContext('2d'); ctx.fillStyle = color; ctx.fillRect(0, 0, 1, 1);
  return Array.from(ctx.getImageData(0, 0, 1, 1).data).slice(0, 3);
})"""


def _worst_contrasts(page, selectors):
    """Contrast of each element's text against the real pixels behind it (photo, wash, card): read every text
    colour first, hide all glyphs once, photograph each element's box, and compare with the worst pixel."""
    import io

    from PIL import Image

    colours = page.evaluate(TEXT_RGB, selectors)
    page.add_style_tag(content="main.hero * { color: transparent !important; }")
    out = {}
    for selector, rgb in zip(selectors, colours, strict=True):
        shot = page.locator(selector).first.screenshot()
        image = Image.open(io.BytesIO(shot)).convert("RGB")
        raw = (
            image.get_flattened_data()
            if hasattr(image, "get_flattened_data")
            else image.getdata()
        )  # Pillow 13 renamed it
        pixels = sorted(_luminance(p) for p in raw)
        low, high = (
            pixels[int(len(pixels) * 0.03)],
            pixels[int(len(pixels) * 0.97)],
        )  # ignore borders and antialiasing
        lt = _luminance(rgb)
        out[selector] = (
            (low + 0.05) / (lt + 0.05)
            if lt < low
            else (lt + 0.05) / (high + 0.05)
            if lt > high
            else 1.0
        )
    return out


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [1280, 390])
def test_text_over_the_photo_meets_contrast_in_both_themes(
    browser, site, scheme, width
):
    context = browser.new_context(
        color_scheme=scheme, viewport={"width": width, "height": 900}
    )
    page = context.new_page()
    page.goto(f"{site}/index.html")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(700)  # past the entrance animations
    results = _worst_contrasts(page, HERO_TEXT)
    context.close()
    print(
        f"\n{scheme} {width}px worst contrast:",
        {k.split()[-1]: round(v, 1) for k, v in results.items()},
    )
    for selector, ratio in results.items():
        assert ratio >= 4.5, (
            f"{selector} is {ratio:.2f}:1 over the photo in {scheme} mode at {width}px"
        )
