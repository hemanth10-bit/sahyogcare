"""PDF to per-page text. OCR is local-only: Vercel functions have no Tesseract, so it degrades to needs_ocr."""

from __future__ import annotations

import io
import shutil
from dataclasses import dataclass

from pypdf import PdfReader

MIN_TEXT = 20  # chars; below this a page counts as image-only


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


@dataclass
class Parsed:
    pages: list[str]
    empty_pages: list[int]  # 1-based pages with no text after any OCR attempt

    @property
    def needs_ocr(self) -> bool:
        return not any(len(p.strip()) >= MIN_TEXT for p in self.pages)


def _ocr_page(page) -> str:
    import pytesseract
    from PIL import Image

    return "\n".join(
        pytesseract.image_to_string(Image.open(io.BytesIO(img.data)))
        for img in page.images
    )


def parse_pdf(data: bytes) -> Parsed:
    reader = PdfReader(io.BytesIO(data))
    can_ocr = ocr_available()
    pages: list[str] = []
    empty: list[int] = []
    for i, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        if len(text.strip()) < MIN_TEXT and can_ocr:
            try:
                text = _ocr_page(page)
            except Exception:  # noqa: BLE001  # a bad image must not fail the whole document
                text = ""
        if len(text.strip()) < MIN_TEXT:
            empty.append(i)
        pages.append(text)
    return Parsed(pages, empty)
