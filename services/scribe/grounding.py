"""S7: no medicine, dose or duration appears in a draft unless the doctor said it.

The model proposes; this code decides, and it does not trust the model. A medicine whose words are not in the
transcript is dropped. A molecule the doctor never named (a class such as "antibiotic", or a molecule the model
supplied itself) becomes "[doctor to specify]". A dose, frequency or duration containing a number the doctor
never said is cleared. Brand names map to molecules from a small fixed table, never from the model.
"""

import re

from .models import SPECIFY, MedLine

# A fixed, reviewable table (agent-drafted; a pharmacist should extend and check it).
BRANDS = {
    "crocin": "paracetamol",
    "dolo": "paracetamol",
    "calpol": "paracetamol",
    "brufen": "ibuprofen",
    "glycomet": "metformin",
    "zithromax": "azithromycin",
}

_WORDS = {
    **{
        w: str(i)
        for i, w in enumerate(
            [
                "zero",
                "one",
                "two",
                "three",
                "four",
                "five",
                "six",
                "seven",
                "eight",
                "nine",
                "ten",
                "eleven",
                "twelve",
                "thirteen",
                "fourteen",
                "fifteen",
                "sixteen",
                "seventeen",
                "eighteen",
                "nineteen",
                "twenty",
            ]
        )
    },
    "thirty": "30",
    "forty": "40",
    "fifty": "50",
    "sixty": "60",
    # the same numbers as a Hindi-English dictation says them
    "ek": "1",
    "do": "2",
    "teen": "3",
    "char": "4",
    "paanch": "5",
    "chhe": "6",
    "saat": "7",
    "aath": "8",
    "nau": "9",
    "das": "10",
}


def norm(text: str) -> str:
    """Lower-case, number words as digits, single spaces. Used on both sides of every comparison."""
    t = re.sub(r"[^\w\s./%-]", " ", text.lower())
    return " ".join(_WORDS.get(w, w) for w in t.split())


def _numbers(text: str) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?", norm(text))


def _ok_numbers(value: str | None, transcript_numbers: set[str]) -> str | None:
    if not value or not value.strip():
        return None
    return (
        value.strip() if all(n in transcript_numbers for n in _numbers(value)) else None
    )


def ground(transcript: str, medicines: list[MedLine]) -> tuple[list[dict], list[str]]:
    """Returns (lines, warnings). Each line: said, molecule (or None), dose, frequency, duration, status
    ('ok' with a molecule, 'unspecified' without one)."""
    t = norm(transcript)
    t_numbers = set(_numbers(transcript))
    lines: list[dict] = []
    warnings: list[str] = []
    seen: set[str] = set()
    for m in medicines:
        said = (m.said or "").strip()
        if not said or norm(said) not in t:
            warnings.append(
                "A medicine the model proposed was removed: the doctor did not say it."
            )
            continue
        molecule = next(
            (BRANDS[w] for w in norm(said).split() if w in BRANDS), None
        )  # "Crocin 650" -> paracetamol
        if molecule is None and m.molecule and norm(m.molecule) in t:
            molecule = norm(m.molecule)
        if molecule is None and m.molecule:
            warnings.append(
                "A molecule the model supplied was removed: the doctor did not say it."
            )
        key = molecule or norm(said)
        if key in seen:
            continue
        seen.add(key)
        dose = _ok_numbers(m.dose, t_numbers)
        freq = _ok_numbers(m.frequency, t_numbers)
        dur = _ok_numbers(m.duration, t_numbers)
        if (
            (m.dose and not dose)
            or (m.frequency and not freq)
            or (m.duration and not dur)
        ):
            warnings.append(
                "A dose, frequency or duration the doctor did not say was cleared."
            )
        lines.append(
            {
                "said": said,
                "molecule": molecule,
                "dose": dose,
                "frequency": freq,
                "duration": dur,
                "status": "ok" if molecule else "unspecified",
            }
        )
    return lines, warnings


def display_name(line: dict) -> str:
    return line["molecule"] if line.get("molecule") else SPECIFY
