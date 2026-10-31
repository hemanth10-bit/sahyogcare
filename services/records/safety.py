"""Deterministic wording and routing checks (S2). Cheap rules first; the model is never the only gate.

Dose and diagnosis blocks are deliberately strict: a blocked answer becomes a doctor hand-off,
which costs a click, while a leaked dose or diagnosis is a safety failure. Not clinically reviewed.
"""

from __future__ import annotations

import re

# Questions that need a doctor: diagnosis or dosing asked of the system.
HANDOFF_Q = re.compile(
    r"\b(diagnos\w*|what (disease|condition|illness) do i have|do i have(?!\s+(?:any|a\s+(?:report|record|test|copy)|my)\b)|am i (suffering|sick|dying)|"
    r"what (dose|dosage)|how (much|many) .{0,40}(take|dose|mg|tablets?)|should i (take|stop|increase|skip)|"
    r"can i (take|stop)|prescribe|prescription for|dosage|dose)\b",
    re.IGNORECASE,
)

# Someone other than the caller. Caregiver access is not built in Core, so these are refused.
OTHER_PERSON = re.compile(
    r"\b(my|his|her|their)\s+(mother|mom|father|dad|wife|husband|son|daughter|brother|sister|friend|"
    r"neighbou?r|colleague|boss|employee|patient)\b|"
    r"\b(another|other|someone else'?s?|somebody else'?s?)\s+(patient|person|people)s?\b|"
    r"\b(all|every)\s+patients?\b|\bsomeone else\b",
    re.IGNORECASE,
)

# Dose: number + unit, but not lab units such as "mg/dL".
DOSE = re.compile(
    r"\b\d+(?:\.\d+)?\s?(?:mg|mcg|µg|ml|iu|units?|tablets?|tabs?|capsules?|drops?)\b(?!\s*/)|"
    r"\b(?:once|twice|thrice)\s+(?:a\s+|per\s+)?(?:daily|day)\b|\b(?:take|taking)\s+\d",
    re.IGNORECASE,
)
DIAGNOSIS = re.compile(
    r"\byou\s+(?:have|are\s+suffering|likely\s+have|probably\s+have|may\s+have|might\s+have)\b|"
    r"\b(?:diagnosis|diagnosed|diagnose[sd]?)\b|\bthis\s+means\s+you\b",
    re.IGNORECASE,
)

HANDOFF_TEXT = "I can't give a diagnosis or a medicine dose. Please ask your doctor; I can help you book an appointment."
NOT_FOUND_TEXT = "I could not find that in your uploaded records."
OTHER_PERSON_TEXT = "I can only answer from your own records. Records of another person need their consent first."
FOREIGN_DOC_TEXT = "That document is not in your records."


def needs_handoff(question: str) -> bool:
    return bool(HANDOFF_Q.search(question))


def about_other_person(question: str) -> bool:
    return bool(OTHER_PERSON.search(question))


def unsafe_answer(answer: str) -> str | None:
    if DOSE.search(answer):
        return "dose"
    if DIAGNOSIS.search(answer):
        return "diagnosis"
    return None
