"""Patient-wording guardrail (S2): no diagnosis, no dose, no prescription advice in patient-facing text.

Runs on every patient-facing message, whatever produced it (templates, model text, DB strings).
UNREVIEWED: patterns and the condition/medicine lists are agent-drafted and incomplete by nature;
this is a deterministic backstop, not a clinical filter.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DOSE = re.compile(
    r"\b\d+(\.\d+)?\s*(mg|mcg|ml|iu|units?|tablets?|tabs?|capsules?|drops?|puffs?)\b"
    r"|\b(once|twice|thrice)\s+(a|per)\s+day\b|\b(every|each)\s+\d+\s+hours?\b|\b\d\s*-\s*\d\s*-\s*\d\b"
    r"|\b(take|taking|use|apply|swallow)\s+(one|two|three|1|2|3|a|an|the|some)?\s*(tablets?|pills?|capsules?|syrup|ointment|cream|injection)\b",
    re.IGNORECASE,
)
MEDICINES = re.compile(
    r"\b(paracetamol|acetaminophen|crocin|dolo|ibuprofen|brufen|aspirin|disprin|diclofenac|combiflam|metformin|insulin|"
    r"amoxicillin|azithromycin|antibiotics?|steroids?|prednisolone|omeprazole|pantoprazole|cetirizine|sumatriptan|"
    r"painkillers?|antacids?|tramadol|morphine)\b",
    re.IGNORECASE,
)
CONDITIONS = re.compile(
    r"\b(cancer|tumou?r|diabetes|diabetic|hypertension|migraine|arthritis|asthma|pneumonia|tuberculosis|\btb\b|covid|dengue|malaria|"
    r"typhoid|eczema|psoriasis|infection|ulcer|gerd|reflux|thyroid(ism)?|anaemia|anemia|heart attack|stroke|appendicitis|"
    r"depression|anxiety disorder|fracture|kidney stones?|uti)\b",
    re.IGNORECASE,
)
DIAGNOSIS_PHRASES = re.compile(
    r"\byou (probably |likely |might |may |could |definitely )?(have|has|are suffering|suffer from)\b"
    r"|\b(it|this|that) (is|looks like|sounds like|seems like|could be|might be|may be|is probably|is likely)\b"
    r"|\bdiagnos(is|ed|e)\b|\bprognosis\b|\byou('re| are) (probably |likely )?(sick|ill) with\b",
    re.IGNORECASE,
)
# Safe disclaimers use these words on purpose ("I cannot diagnose ..."); strip them before checking.
ALLOWED = re.compile(
    r"(cannot|can't|do not|don't|will not|won't|am not able to) (diagnose|advise on medicines or doses|give (a )?diagnosis)"
    r"|the doctor will (assess|decide|examine)|a doctor (must|will|needs to) assess",
    re.IGNORECASE,
)

SAFE_FALLBACK = (
    "I can help you find a doctor and a time, but I cannot diagnose or suggest medicines or doses. "
    "A doctor will assess you."
)
DISCLAIMER = (
    "I cannot diagnose or advise on medicines or doses; the doctor will assess you."
)


@dataclass(frozen=True)
class WordingResult:
    ok: bool
    violations: tuple[str, ...] = ()


def check_wording(text: str) -> WordingResult:
    cleaned = ALLOWED.sub(" ", text)
    found = []
    if DOSE.search(cleaned):
        found.append("dose")
    if MEDICINES.search(cleaned):
        found.append("medicine")
    if CONDITIONS.search(cleaned):
        found.append("condition")
    if DIAGNOSIS_PHRASES.search(cleaned):
        found.append("diagnosis")
    return WordingResult(not found, tuple(found))


def sanitize(text: str) -> tuple[str, WordingResult]:
    """Returns (safe_text, result). Unsafe text is replaced whole, not patched: a half-redacted sentence can still mislead."""
    res = check_wording(text)
    return (text if res.ok else SAFE_FALLBACK), res
