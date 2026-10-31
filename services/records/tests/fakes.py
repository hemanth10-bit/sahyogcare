"""Tiny local stand-ins for the shared LLM and embedder, plus a hand-rolled PDF writer (no extra dependency)."""

from __future__ import annotations

import hashlib
import math
import re

from pypdf import PdfWriter

from services.records.models import AnswerDraft


class WordEmbedder:
    """Deterministic bag-of-words hashing into 1024 dims, so similar text is near in cosine space."""

    def __init__(self) -> None:
        self.calls: list[int] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(len(texts))
        out = []
        for t in texts:
            v = [0.0] * 1024
            for w in re.findall(r"[a-z0-9]+", t.lower()):
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 1024] += 1.0
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out


CHUNK_RE = re.compile(
    r"\[chunk:([0-9a-f-]{36})\] \(page [^)]*\)\n(.*?)\n\[/chunk\]", re.DOTALL
)


class ExtractiveLLM:
    """Answers with the first retrieved chunk, citing it. Records prompts so tests can inspect them."""

    def __init__(self, cite=None, answer=None) -> None:
        self.prompts: list[str] = []
        self.cite, self.answer = cite, answer

    def complete(self, prompt, schema, *, trace_id, timeout_s=20):
        self.prompts.append(prompt)
        chunks = CHUNK_RE.findall(prompt)
        if not chunks:
            return AnswerDraft(supported=False, answer="")
        cid, text = chunks[0]
        return AnswerDraft(
            supported=True,
            answer=self.answer or f"Your report says: {text[:160]}",
            cited_chunk_ids=self.cite or [cid],
        )


class BrokenLLM:
    def complete(self, *a, **k):
        raise TimeoutError("boom")


def make_pdf(pages: list[str]) -> bytes:
    """Text PDF with one Helvetica text object per page."""
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    w = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = w._add_object(font)
    for text in pages:
        page = w.add_blank_page(width=612, height=792)
        lines = [
            ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            for ln in text.split("\n")
        ]
        body = (
            "BT /F1 11 Tf 14 TL 50 740 Td "
            + " T* ".join(f"({ln}) Tj" for ln in lines)
            + " ET"
        )
        s = DecodedStreamObject()
        s.set_data(body.encode("latin-1", "replace"))
        page[NameObject("/Contents")] = w._add_object(s)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
    import io

    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def blank_pdf(n: int = 1) -> bytes:
    import io

    w = PdfWriter()
    for _ in range(n):
        w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()
