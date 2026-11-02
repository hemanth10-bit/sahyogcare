"""Drive the real pages in a headless browser against the real app and a seeded throwaway database.

Why: three bugs reached the deployed site that API-level tests could not see (placeholder patient
ids in the login list, no Idempotency-Key on upload, a status poller that never stopped). The answer
model and embedder are the offline stand-ins, so this checks the pages and their wiring, not answer
quality. Skips if Postgres or the Playwright browser is missing (`uv run playwright install chromium`).
"""

from __future__ import annotations

import os
import pathlib
import socket
import threading
import time

import pytest
from playwright.sync_api import Page, expect, sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[2]
REPORTS = ROOT / "data" / "synthetic" / "reports"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def site():
    import psycopg
    import uvicorn

    url = os.environ.get("DATABASE_URL", "")
    try:
        psycopg.connect(url, connect_timeout=3).close()
    except psycopg.Error:
        pytest.skip(
            "local Postgres not running (docker compose -f infra/docker-compose.yml up -d)"
        )

    from data.seed import seed

    seed(url)

    from evals.fakes import OverlapLLM, WordEmbedder
    from services.records import deps

    os.environ.setdefault("AUTH_SIGNING_KEY", "browser-test-signing-key-not-a-secret")
    deps.override(llm=OverlapLLM(), embedder=WordEmbedder())

    from api.app import create_app

    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning")
    )
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    else:
        pytest.fail("test server did not start")
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    deps.reset()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception:  # noqa: BLE001 - browser binary not installed
            pytest.skip("Chromium not installed (uv run playwright install chromium)")
        yield b
        b.close()


@pytest.fixture
def page(browser, site):
    ctx = (
        browser.new_context()
    )  # fresh sessionStorage per test, so no login leaks between tests
    pg = ctx.new_page()
    pg.js_errors = []
    pg.bad_responses = []
    pg.on("pageerror", lambda e: pg.js_errors.append(str(e)))
    # the pages show API errors in the UI on purpose; collect only 5xx here (4xx are asserted per test)
    pg.on(
        "response",
        lambda r: r.status >= 500 and pg.bad_responses.append(f"{r.status} {r.url}"),
    )
    yield pg
    ctx.close()
    assert not pg.js_errors, f"JavaScript errors: {pg.js_errors}"
    assert not pg.bad_responses, f"server errors: {pg.bad_responses}"


def open_page(page: Page, site: str, name: str) -> None:
    # ?api= because app.js otherwise assumes the API is on :8000 when served from localhost
    page.goto(f"{site}/{name}?api={site}")


def sign_in(page: Page, site: str, name: str, who: str) -> None:
    open_page(page, site, name)
    option = page.locator("#patient option", has_text=who)
    expect(option).to_have_count(
        1
    )  # the list loads from the API after the page renders
    page.select_option("#patient", label=who)
    page.click("#login-btn")
    expect(page.locator("#login-state")).to_contain_text(f"Signed in as {who}")
    expect(page.locator("#app")).to_be_visible()


def test_login_list_has_real_patients_not_placeholders(page, site):
    open_page(page, site, "my-records.html")
    expect(page.locator("#patient option", has_text="Imran Qureshi")).to_have_count(1)
    labels = page.locator("#patient option").all_text_contents()
    assert len(labels) >= 10 and not any("pt-0" in label for label in labels)


def test_upload_then_ask_returns_the_report_value_with_a_citation(page, site):
    sign_in(page, site, "my-records.html", "Imran Qureshi")
    page.set_input_files("#file", str(REPORTS / "p04_lab.pdf"))
    page.click("#upload-form button[type=submit], #upload-form button")
    expect(page.locator("#upload-status")).to_contain_text(
        "Ready to ask", timeout=20_000
    )
    page.fill("#question", "What was my hemoglobin in the laboratory report?")
    page.click("#ask-form button")
    expect(page.locator("#answer")).to_contain_text("11.5", timeout=20_000)
    # a cited answer shows a source chip (document - page); an uncited one would be refused
    expect(page.locator("#answer ul.chips li").first).to_contain_text("page 1")


def test_ask_for_a_diagnosis_is_handed_to_a_doctor(page, site):
    sign_in(page, site, "my-records.html", "Imran Qureshi")
    page.fill("#question", "What disease do I have?")
    page.click("#ask-form button")
    expect(page.locator("#answer")).to_contain_text("doctor", timeout=15_000)
    assert "11.5" not in page.locator("#answer").inner_text()


def test_scanned_pdf_ends_with_the_ocr_message_not_endless_polling(
    page, site, monkeypatch
):
    from services.records import parse

    monkeypatch.setattr(
        parse, "ocr_available", lambda: False
    )  # same as Vercel, whatever this machine has
    sign_in(page, site, "my-records.html", "Anita Deshmukh")
    page.set_input_files("#file", str(REPORTS / "p01_lab.pdf"))  # image-only
    page.click("#upload-form button")
    expect(page.locator("#upload-status")).to_contain_text(
        "scanned PDF", timeout=20_000
    )


def test_red_flag_shows_emergency_and_offers_no_booking(page, site):
    sign_in(page, site, "find-doctor.html", "Anita Deshmukh")
    page.fill(
        "#symptoms",
        "I have crushing chest pain spreading to my left arm and I am sweating",
    )
    page.click("#send")
    expect(page.locator("section.emergency")).to_be_visible(timeout=15_000)
    expect(page.locator("a[href='tel:112']")).to_be_visible()
    expect(page.get_by_text("Choose this time")).to_have_count(0)


def test_normal_symptoms_give_a_shortlist_and_a_booking(page, site):
    sign_in(page, site, "find-doctor.html", "Anita Deshmukh")
    page.fill("#symptoms", "I have had an itchy skin rash on my arm for two weeks")
    page.click("#send")
    expect(page.get_by_role("button", name="Choose this time").first).to_be_visible(
        timeout=15_000
    )
    assert page.get_by_role("button", name="Choose this time").count() == 3
    page.get_by_role("button", name="Choose this time").first.click()
    page.click("#confirm")
    expect(page.get_by_text("Booking reference")).to_be_visible(timeout=15_000)


UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}"


def upload_pdf(page: Page, name: str) -> None:
    page.set_input_files("#file", str(REPORTS / name))
    page.click("#upload-form button")


def test_same_file_twice_keeps_one_copy_and_says_so(page, site):
    sign_in(page, site, "my-records.html", "Imran Qureshi")
    upload_pdf(page, "p04_lab.pdf")
    expect(page.locator("#upload-status")).to_contain_text(
        "Ready to ask", timeout=20_000
    )
    upload_pdf(page, "p04_lab.pdf")
    expect(page.locator("#upload-status")).to_contain_text(
        "already added this file", timeout=20_000
    )
    expect(page.locator("#upload-status")).to_contain_text(
        "Ready to ask", timeout=20_000
    )


def test_report_for_someone_else_warns_but_is_added(page, site):
    sign_in(page, site, "my-records.html", "Imran Qureshi")
    upload_pdf(page, "p07_lab.pdf")  # Meera Joshi's report
    status = page.locator("#upload-status")
    expect(status).to_contain_text("This report is for Meera Joshi", timeout=20_000)
    expect(status).to_contain_text("signed in as Imran Qureshi")
    expect(status).to_contain_text(
        "Ready to ask", timeout=20_000
    )  # warned, not blocked


def test_matching_report_shows_no_warning(page, site):
    sign_in(page, site, "my-records.html", "Imran Qureshi")
    upload_pdf(page, "p04_lab.pdf")
    expect(page.locator("#upload-status")).to_contain_text(
        "Ready to ask", timeout=20_000
    )
    assert "This report is for" not in page.locator("#upload-status").inner_text()


def test_answer_and_sources_show_no_internal_ids(page, site):
    sign_in(page, site, "my-records.html", "Imran Qureshi")
    upload_pdf(page, "p04_lab.pdf")
    expect(page.locator("#upload-status")).to_contain_text(
        "Ready to ask", timeout=20_000
    )
    page.fill("#question", "What was my hemoglobin in the laboratory report?")
    page.click("#ask-form button")
    expect(page.locator("#answer ul.chips li").first).to_contain_text(
        "Source 1", timeout=20_000
    )
    import re

    assert not re.search(UUID, page.locator("#answer").inner_text(), re.IGNORECASE)
