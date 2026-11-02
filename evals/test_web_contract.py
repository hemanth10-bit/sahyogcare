"""The pages talk to the real API, but nothing drove them against it until a user hit these on Vercel.
These checks tie web/app.js to the backend's rules so the same two mismatches cannot come back."""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = (ROOT / "web" / "app.js").read_text()
INGEST = (ROOT / "services" / "records" / "ingest.py").read_text()


def test_document_upload_sends_an_idempotency_key():
    # API-CONTRACT: every write takes a client-generated key; the upload without it returns 422/400
    call = re.search(r'api\("/w2/documents",\s*\{[^}]*\}[^)]*\)', JS).group(0)
    assert "Idempotency-Key" in call


def test_page_stops_polling_on_every_terminal_status_the_backend_sets():
    # statuses ingest.py writes as final; a missing one makes the page poll for a minute and show a raw word
    terminal = set(
        re.findall(
            r'status = \'(ready|failed|needs_ocr)\'|"(ready|failed|needs_ocr)"', INGEST
        )
    )
    terminal = {a or b for a, b in terminal} | {"ready", "failed", "needs_ocr"}
    stop = re.search(
        r'\[("[a-z_]+"(?:,\s*"[a-z_]+")*)\]\.includes\(d\.status\)', JS
    ).group(1)
    for status in terminal:
        assert f'"{status}"' in stop, f"page never stops polling on {status}"
