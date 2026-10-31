"""PHI tagging. Regex tagger for Indian phone, ABHA, Aadhaar-like and email patterns.

Presidio is pinned but needs a spaCy model download, which a serverless host cannot do; the
egress scrubber that would use it is Pro tier. Tagging here only sets document.phi_status.
"""

from __future__ import annotations

import re

PATTERNS = {
    "phone": re.compile(r"(?<!\d)(?:\+91[- ]?)?[6-9]\d{9}(?!\d)"),
    "abha": re.compile(r"(?<!\d)\d{2}-\d{4}-\d{4}-\d{4}(?!\d)"),
    "aadhaar": re.compile(r"(?<!\d)\d{4}\s\d{4}\s\d{4}(?!\d)"),
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
}


def tag(text: str) -> list[str]:
    return [k for k, rx in PATTERNS.items() if rx.search(text)]
