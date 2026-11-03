"""Static files must carry the right content type even on a minimal Linux runtime.

Python 3.12's built-in MIME table has no .webp; a developer's machine often learns it from a system file
(macOS: /etc/apache2/mime.types) while Vercel's runtime has none, so the photos went out as
application/octet-stream. The test swaps in a defaults-only table, which is what the deployed runtime has.
"""

import mimetypes

from fastapi.testclient import TestClient

from api.app import create_app


def test_webp_is_served_as_webp_on_a_runtime_without_system_mime_files(monkeypatch):
    monkeypatch.setattr(
        mimetypes, "_db", mimetypes.MimeTypes(filenames=())
    )  # built-in defaults only
    assert (
        mimetypes.guess_type("lobby.webp")[0] is None
    )  # the deployed runtime's starting point
    client = TestClient(create_app())
    for name in ("lobby.webp", "lobby-sm.webp"):
        r = client.get(f"/{name}")
        assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    assert client.get("/logo.png").headers["content-type"] == "image/png"
    assert client.get("/style.css").headers["content-type"].startswith("text/css")
