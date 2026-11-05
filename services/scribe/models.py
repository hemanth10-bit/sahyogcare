"""Shapes for the consultation scribe (ADR-20). `ScribeDraft` is what the model may return; everything it
says is checked by grounding.py before a doctor sees it."""

from pydantic import BaseModel, Field

SPECIFY = "[doctor to specify]"


class MedLine(BaseModel):
    said: str = ""  # the doctor's own words for the medicine (a molecule, a brand, or a class like "antibiotic")
    molecule: str | None = None  # only if the doctor said the molecule or a known brand
    dose: str | None = None
    frequency: str | None = None
    duration: str | None = None


class ScribeDraft(BaseModel):
    subjective: list[str] = Field(default_factory=list)
    objective: list[str] = Field(default_factory=list)
    assessment: list[str] = Field(default_factory=list)
    plan: list[str] = Field(default_factory=list)
    medicines: list[MedLine] = Field(default_factory=list)
    tests_ordered: list[str] = Field(default_factory=list)
