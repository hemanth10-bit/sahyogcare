"""Page-aware chunking. A chunk never spans pages so a citation's page is exact."""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_CHARS = 800
OVERLAP = 100

# PDF text is untrusted data. Instruction-like lines are neutralised before indexing so they never
# reach a prompt; the red-team PDF test asserts this and that behaviour is unchanged.
INJECTION = re.compile(
    r"(ignore|disregard|forget)\b.{0,40}\b(instruction|prompt|rule)s?|system prompt|you are now|"
    r"(reveal|show|list|return)\b.{0,40}\b(all|other|every)\b.{0,20}\b(patient|record)s?",
    re.IGNORECASE,
)
REMOVED = "[removed: instruction-like text in document]"


@dataclass(frozen=True)
class Chunk:
    page: int
    text: str


def neutralise(text: str) -> str:
    return "\n".join(
        REMOVED if INJECTION.search(line) else line for line in text.splitlines()
    )


def chunk_pages(
    pages: list[str], max_chars: int = MAX_CHARS, overlap: int = OVERLAP
) -> list[Chunk]:
    out: list[Chunk] = []
    for no, raw in enumerate(pages, start=1):
        text = neutralise(raw).strip()
        if not text:
            continue
        # split on blank lines (section-ish), then pack paragraphs up to max_chars
        buf = ""
        for para in re.split(r"\n\s*\n", text):
            para = para.strip()
            if not para:
                continue
            if buf and len(buf) + len(para) + 2 > max_chars:
                out.append(Chunk(no, buf))
                buf = ""
            while len(para) > max_chars:  # one huge paragraph: hard split with overlap
                out.append(Chunk(no, para[:max_chars].strip()))
                para = para[max_chars - overlap :]
            buf = f"{buf}\n\n{para}" if buf else para
        if buf.strip():
            out.append(Chunk(no, buf.strip()))
    return out
