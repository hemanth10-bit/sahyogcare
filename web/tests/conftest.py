"""Shared browser fixtures: one headless Chromium per module, a server starter, and a page that fails
its test on JavaScript errors or server (5xx) responses."""

from __future__ import annotations

import socket
import threading
import time

import pytest
from playwright.sync_api import sync_playwright


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception:  # noqa: BLE001 - browser binary not installed
            pytest.skip("Chromium not installed (uv run playwright install chromium)")
        yield b
        b.close()


@pytest.fixture(scope="module")
def serve():
    """serve(app) -> base url of the app running on a free port in this process (so overrides apply)."""
    import uvicorn

    servers = []

    def start(app) -> str:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        )
        threading.Thread(target=server.run, daemon=True).start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.1)
        else:
            pytest.fail("test server did not start")
        servers.append(server)
        return f"http://127.0.0.1:{port}"

    yield start
    for server in servers:
        server.should_exit = True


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
