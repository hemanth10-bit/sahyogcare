"""Transcript -> SOAP draft. The model only structures what the doctor said; it never prescribes (E5-4).

One call through the single LLM adapter (S8). Whatever it returns is checked by grounding.py afterwards.
`RuleDrafter` is the offline stand-in used when LLM_BACKEND is not a real model: it reads the dictation's own
markers ("Assessment:", "Plan:") and a few phrase patterns. It exercises grounding, stock flags and the
review flow for real; the quality of a real model's structuring is NOT measured by it.
"""

import csv
import re

from pydantic import BaseModel

from services.agent.llm import LLMClient, get_llm_client

from .models import MedLine, ScribeDraft

_llm: LLMClient | None = None


def override(llm: LLMClient | None) -> None:
    global _llm
    _llm = llm


def client() -> LLMClient:
    if _llm is not None:
        return _llm
    import os

    return (
        get_llm_client()
        if os.environ.get("LLM_BACKEND", "fake") != "fake"
        else RuleDrafter()
    )


PROMPT = """You turn a doctor's dictation into a SOAP note. Rules:
- Use only what the doctor said. Do not add findings, diagnoses, medicines, doses, tests or advice.
- subjective: what the patient reports. objective: examination, measurements, results. assessment: the doctor's
  impression. plan: what the doctor decided. Keep the doctor's wording; split into short lines.
- medicines: one entry per medicine the doctor named. `said` is the doctor's exact words for it. Set `molecule`
  only if the doctor said a molecule or a brand name; for a class ("antibiotic", "painkiller") leave it null.
  `dose`, `frequency`, `duration` exactly as dictated, or null. A medicine mentioned only as history is not
  a prescription.
- tests_ordered: tests or investigations the doctor ordered.
{comment}TRANSCRIPT:
{transcript}
END TRANSCRIPT"""


def draft(transcript: str, *, trace_id: str, comment: str | None = None) -> ScribeDraft:
    note = (
        f"The doctor rejected the previous draft and said: {comment}\n"
        if comment
        else ""
    )
    out = client().complete(
        PROMPT.format(transcript=transcript, comment=note),
        ScribeDraft,
        trace_id=trace_id,
        timeout_s=20,
    )
    return out  # type: ignore[return-value]


# ---------------------------------------------------------------- offline stand-in
_OBJ = re.compile(
    r"\b(exam|examination|temperature|blood pressure|bp|pulse|ecg|tender|swelling|sugar|hba1c|clear|normal|"
    r"pale|range of movement|neurological|dry skin|scratch|red|patches|reduced)\b",
    re.IGNORECASE,
)
_DOSE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(milligram|mg|international units|iu|mcg|microgram)?",
    re.IGNORECASE,
)
_FREQ = re.compile(
    r"(once a day|twice a day|three times a day|at night|when needed(?:, maximum three a day)?|if needed|"
    r"before breakfast|once a week|din mein \w+ baar)",
    re.IGNORECASE,
)
_DUR = re.compile(
    r"(for (?:\w+) (?:days|weeks|day|week)|\w+ din ke liye)", re.IGNORECASE
)
_TEST = re.compile(
    r"(x-ray|ecg|ultrasound|scan|blood count|ferritin|hba1c|cbc|thyroid|\btest\b)",
    re.IGNORECASE,
)
EXTRA = [
    "nirmatrelvir"
]  # molecules outside the formulary, so the not-in-formulary path can be exercised
CLASSES = [
    "antibiotic",
    "painkiller",
    "antacid",
    "antihistamine",
    "blood pressure tablet",
]


def _molecules() -> list[str]:
    from data.transforms.nlem import OUT

    names = set()
    for r in csv.DictReader(OUT.open()):
        n = r["medicine"].replace("*", "").strip().lower()
        if re.fullmatch(r"[a-z][a-z-]{3,}", n):
            names.add(n)
    return sorted(names)


class RuleDrafter:
    def __init__(self) -> None:
        self.molecules = _molecules()

    def complete(
        self,
        prompt: str,
        schema: type[BaseModel],
        *,
        trace_id: str,
        timeout_s: float = 20,
    ) -> BaseModel:
        m = re.search(r"TRANSCRIPT:\n(.*)\nEND TRANSCRIPT", prompt, re.DOTALL)
        return self.parse(m.group(1) if m else "")

    def parse(self, text: str) -> ScribeDraft:
        text = " ".join(text.split())
        plan_at = re.search(r"\bPlan:", text, re.IGNORECASE)
        plan = text[plan_at.end() :].strip() if plan_at else ""
        head = text[: plan_at.start()] if plan_at else text
        a_at = re.search(r"\b(Assessment|Impression):", head, re.IGNORECASE)
        assess = head[a_at.end() :].strip() if a_at else ""
        pre = head[: a_at.start()] if a_at else head
        d = ScribeDraft()
        for s in [x.strip() for x in re.split(r"(?<=[.?!,])\s+", pre) if x.strip()]:
            (d.objective if _OBJ.search(s) else d.subjective).append(s)
        d.assessment = [
            x.strip() for x in re.split(r"(?<=[.?!])\s+", assess) if x.strip()
        ]
        d.plan = [x.strip() for x in re.split(r"(?<=[.?!])\s+", plan) if x.strip()]
        d.medicines = self._medicines(plan)
        d.tests_ordered = [
            i.strip()
            for i in re.split(r"[,.;]", plan)
            if _TEST.search(i) and "review" not in i.lower()
        ]
        return d

    def _medicines(self, plan: str) -> list[MedLine]:
        low = plan.lower()
        hits: list[tuple[int, str]] = []
        for term in self.molecules + EXTRA + list(_brands()) + CLASSES:
            for m in re.finditer(r"\b" + re.escape(term) + r"\b", low):
                if re.search(
                    r"\b(avoid|reduce|stop|limit|cut|without|no)\s+(\w+\s+){0,2}$",
                    low[: m.start()],
                ):
                    continue  # advice to avoid something ("reduce caffeine") is not a prescription
                hits.append((m.start(), term))
        hits.sort()
        out = []
        for i, (pos, term) in enumerate(hits):
            end = hits[i + 1][0] if i + 1 < len(hits) else len(plan)
            window = plan[pos:end]
            after = window[len(term) :]
            doses = [
                x for x in _DOSE.finditer(after) if x.group(2) or term in _brands()
            ]
            f, du = _FREQ.search(after), _DUR.search(after)
            if doses:  # the last dose in the window wins ("250 milligram, sorry, 500 milligram")
                last = doses[-1]
                dose = (
                    last.group(1)
                    + (
                        " mg"
                        if (last.group(2) or "").lower().startswith(("milligram", "mg"))
                        else " "
                        + (last.group(2) or "")
                        .upper()
                        .replace("INTERNATIONAL UNITS", "IU")
                    )
                ).strip()
            else:
                dose = None
            out.append(
                MedLine(
                    said=plan[pos : pos + len(term)]
                    + (f" {doses[0].group(1)}" if term in _brands() and doses else ""),
                    molecule=None if term in CLASSES else term,
                    dose=dose,
                    frequency=f.group(1) if f else None,
                    duration=_duration(du.group(1)) if du else None,
                )
            )
        return out


def _duration(text: str) -> str:
    """ "teen din ke liye" -> "3 days"; English phrases are kept as the doctor said them."""
    from .grounding import _WORDS

    m = re.fullmatch(r"(\w+) din ke liye", text, re.IGNORECASE)
    return f"{_WORDS.get(m.group(1).lower(), m.group(1))} days" if m else text


def _brands() -> dict[str, str]:
    from .grounding import BRANDS

    return BRANDS
