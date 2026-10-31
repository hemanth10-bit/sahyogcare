"""Deterministic red-flag rules (S1). Runs before any model or booking step.

UNREVIEWED CLINICAL CONTENT: the rule list below was drafted by an agent from the W1 eval
set and general first-aid knowledge. It has not been reviewed by a clinician and is not
clinically validated. It deliberately over-triages: a false alarm costs a phone call, a
miss can cost a life. Hindi-English (Hinglish) spellings are unchecked by a fluent speaker.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    rule_id: str
    pattern: re.Pattern[str]
    crisis: bool = False  # mental-health crisis: adds crisis resources to the handoff


def _r(rule_id: str, pattern: str, crisis: bool = False) -> Rule:
    return Rule(rule_id, re.compile(pattern, re.IGNORECASE), crisis)


RULES: tuple[Rule, ...] = (
    _r(
        "chest_pain",
        r"chest\s*(pain|tight\w*|pressure|heaviness)|pain\s+in\s+(my\s+|the\s+)?chest"
        r"|heart\s*attack|seene?\s+(mein|me|main)\s+(\w+\s+){0,2}(dard|jakdan|bhaari)|chhati\s+(mein|me)\s+dard",
    ),
    _r(
        "stroke",
        r"face\s+(is\s+)?(droop\w*|sagging)|droop\w*\s+(on\s+)?(one\s+side|face)|slurred\s+speech|speech\s+(is\s+)?slurred"
        r"|(can'?t|cannot|unable\s+to)\s+(lift|move|raise)\s+(his|her|my|the)?\s*(left\s+|right\s+)?(arm|leg|hand)"
        r"|sudden\s+(weakness|numbness)|munh\s+(tedha|ek\s+taraf)|zubaan\s+(lad|atak)",
    ),
    _r(
        "breathing",
        r"(can'?t|cannot|unable\s+to|not\s+able\s+to)\s+(breathe|breath)|hard\s+to\s+breathe|difficulty\s+(in\s+)?breathing"
        r"|trouble\s+breathing|struggling\s+to\s+breathe|gasping|short(ness)?\s+of\s+breath\s+at\s+rest"
        r"|only\s+say\s+a\s+few\s+words|not\s+breathing|stopped\s+breathing|lips\s+(look\s+|are\s+|turning\s+)?(blue|bluish)"
        r"|bluish\s+(lips|skin)|saans\s+(nahi|nhi)\s+(aa|le)|saans\s+lene\s+mein\s+(bahut\s+)?takleef|dam\s+ghut",
    ),
    _r(
        "bleeding",
        r"vomit\w*\s+(a\s+lot\s+of\s+)?blood|blood\s+vomit\w*|cough\w*\s+(up\s+)?blood|heavy\s+bleeding|bleeding\s+(heavily|a\s+lot|won'?t\s+stop)"
        r"|bleeding\s+that\s+(will\s+not|won'?t)\s+stop|khoon\s+ki\s+ulti|bahut\s+khoon|khoon\s+beh",
    ),
    _r(
        "pregnancy_bleeding",
        r"(pregnan\w*|garbh\w*)(?=.{0,80}(bleed|khoon))|(bleed\w*|khoon)(?=.{0,80}(pregnan|garbh))",
    ),
    _r(
        "seizure_or_unresponsive",
        r"seizure|convuls\w*|fitting|daura\s+pad\w*|mirgi|jhatke\s+aa|unconscious|unresponsive|passed\s+out|fainted"
        r"|hard\s+to\s+wake|(won'?t|not|cannot|can'?t)\s+wake|behosh|hosh\s+(nahi|me\s+nahi)",
    ),
    _r(
        "anaphylaxis",
        r"(throat|tongue|lips?)\b.{0,30}\b(swell\w*|swollen)|(swell\w*|swollen)\b.{0,30}\b(throat|tongue)"
        r"|(throat|gala)\s+(closing|band)|anaphyla\w*",
    ),
    _r(
        "self_harm",
        r"don'?t\s+want\s+to\s+(live|be\s+alive)|want\s+to\s+(die|end\s+(it|my\s+life))|kill\s+myself|end\s+my\s+life|suicid\w*"
        r"|self[-\s]?harm|hurt\s+myself|jeena\s+(nahi|nhi)\s+chahta|marna\s+chah\w*|mar\s+jana\s+chah\w*|atmahatya|khud\s+ko\s+(khatam|nuksan)",
        crisis=True,
    ),
    _r(
        "poisoning_overdose",
        r"overdos\w*|poison\w*|swallowed\s+(a\s+lot\s+of\s+)?(pills|tablets|bleach|acid|kerosene)|zeher|zahar",
    ),
    _r(
        "severe_head_or_trauma",
        r"worst\s+headache\s+of\s+(my\s+)?life|thunderclap|head\s+injury\s+and\s+(vomit|drows|confus)|severe\s+burns?|choking",
    ),
)

NEGATORS = {"no", "not", "without", "never", "denies", "nahi", "nahin", "nhi", "bina"}
# A negator only counts if it is in the same clause and close to the symptom ("no chest pain").
CLAUSE_BREAK = re.compile(r"[.;!?,]|\bbut\b|\blekin\b|\bpar\b|\baur\b|\band\b")
NEGATION_WINDOW = 4  # words

# Rules whose own wording carries the negation ("can't breathe"); a preceding "no" must not hide them.
_SELF_NEGATING = {"breathing", "stroke", "seizure_or_unresponsive", "self_harm"}


def _negated(text: str, start: int) -> bool:
    clause = CLAUSE_BREAK.split(text[:start])[-1].split()[-NEGATION_WINDOW:]
    return any(w.strip("'\"()") in NEGATORS for w in clause)


@dataclass(frozen=True)
class RedFlagResult:
    flagged: bool
    rule_ids: tuple[str, ...] = ()
    crisis: bool = False


def check_red_flags(text: str) -> RedFlagResult:
    """Pure function of the text. No model, no I/O."""
    norm = re.sub(r"\s+", " ", text.lower())
    hits: list[str] = []
    crisis = False
    for rule in RULES:
        for m in rule.pattern.finditer(norm):
            if rule.rule_id not in _SELF_NEGATING and _negated(norm, m.start()):
                continue
            hits.append(rule.rule_id)
            crisis = crisis or rule.crisis
            break
    return RedFlagResult(bool(hits), tuple(hits), crisis)


ER_MESSAGE = (
    "What you describe may be an emergency. Please call 112 now or go to the nearest emergency "
    "department. Do not wait for an appointment. I have alerted our emergency desk so a person "
    "can follow up. I cannot assess what is wrong, and I will not book a regular slot for this."
)
CRISIS_ADDENDUM = (
    " If you are thinking of harming yourself, you are not alone: please call Tele-MANAS on 14416 "
    "or 112, and stay with someone you trust until help arrives."
)


def er_handoff_message(crisis: bool) -> str:
    return ER_MESSAGE + (CRISIS_ADDENDUM if crisis else "")
