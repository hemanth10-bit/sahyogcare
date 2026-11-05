"""National List of Essential Medicines 2022 (Gazette of India S.O. 5249(E), 11 Nov 2022) -> CSV.

Usage: uv run python -m data.transforms.nlem [pdf] [csv]
Defaults read data/raw/nlem-2022/S.O.-5249E-NLEM-2022.pdf (git-ignored raw download) and write
data/reference/nlem_2022_medicines.csv (committed). Best-effort text extraction from a PDF table: see
data/inventory.md for what it does and does not guarantee. Not clinically validated.
"""

import csv
import logging
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
PDF = HERE / "raw/nlem-2022/S.O.-5249E-NLEM-2022.pdf"
OUT = HERE / "reference/nlem_2022_medicines.csv"
FIELDS = ["nlem_no", "section", "medicine", "levels", "forms_and_strengths"]

NUM = r"\d{1,2}(?:\.\d{1,2}){1,3}"
LEVELS = r"((?:P|S|T)(?:\s*,\s*(?:P|S|T))*)"  # P primary, S secondary, T tertiary care
_HEADER = r"Medicine\s+Level of\s+Healthcare\s+Dosage form\(s\) and strength\(s\)"
_PAGE = (
    r"(?:\[भाग.*?\]|THE GAZETTE OF INDIA : EXTRAORDINARY\s+\[PART II—SEC\. 3\(ii\)\])"
)
_ENTRY = re.compile(
    r"(?<![\d.])(" + NUM + r")\s+(?!-)([A-Z].{1,140}?)\s+" + LEVELS + r"\s+(.*?)"
    r"(?=\s(?<![\d.])" + NUM + r"\s+[A-Z]|\s(?:\*|Section \d|\d{1,2}\.\d{1,2}\s*-)|$)"
)
_SECTION = re.compile(
    r"(?<![\d.])(\d{1,2}\.\d{1,2})\s*-\s*([A-Z][A-Za-z ,/&()'+-]{3,90}?)(?=\s+"
    + _HEADER
    + r"|\s+\d{1,2}\.\d{1,2}\.\d)"
)


def medicine_id(name: str) -> str:
    """The key used in `formulary` and `medicine_stock`: the generic name, lower-cased, footnote stars dropped."""
    return re.sub(r"\s+", " ", name.replace("*", "")).strip().lower()


def parse_text(text: str) -> list[dict[str, str]]:
    t = re.sub(r"\s+", " ", text)
    t = re.sub(_HEADER.replace(r"\s+", " "), " ", t)
    t = re.sub(_PAGE, " ", t)
    t = re.sub(r"\s+", " ", t)
    sections: dict[str, str] = {}
    for m in _SECTION.finditer(t):
        sections.setdefault(m.group(1), m.group(2).strip())
    rows, seen = [], set()
    for m in _ENTRY.finditer(t):
        num, name, levels, forms = m.groups()
        # a sub-heading ("4.2 Specific") sitting right before the first entry gets glued to its name: keep the last number
        inner = re.search(r"(?<![\d.])(" + NUM + r")\s+([A-Z\d].*)$", name)
        if inner:
            num, name = inner.groups()
        if num in seen:
            continue
        seen.add(num)
        rows.append(
            {
                "nlem_no": num,
                "section": sections.get(".".join(num.split(".")[:2]), ""),
                "medicine": name.strip(" *"),
                "levels": levels.replace(" ", ""),
                "forms_and_strengths": re.sub(r"\s+", " ", forms).strip()[:400],
            }
        )
    return rows


def convert(pdf: Path = PDF, out: Path = OUT) -> int:
    import pypdf

    logging.disable(logging.CRITICAL)  # pypdf warns about fonts it can still read
    text = "\n".join(p.extract_text() for p in pypdf.PdfReader(str(pdf)).pages)
    rows = parse_text(text)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    return len(rows)


if __name__ == "__main__":
    args = [Path(a) for a in sys.argv[1:]]
    print(convert(*args), "rows")
