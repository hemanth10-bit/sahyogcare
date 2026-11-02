"""Shared pydantic models for W2: API payloads and the LLM output schema (one definition each)."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field


class AuthContext(BaseModel, frozen=True):
    """Built from the verified token only. The retriever takes this, never a raw id (S3)."""

    patient_id: UUID
    actor: str
    role: str = "patient"
    grantee_id: UUID | None = (
        None  # set only when someone acts for the patient; needs a live consent row
    )

    @classmethod
    def for_patient(cls, patient_id: str | UUID) -> AuthContext:
        return cls(patient_id=UUID(str(patient_id)), actor=f"patient:{patient_id}")


class Citation(BaseModel):
    document_id: str
    chunk_id: str
    page: int | None
    snippet: str


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class AskResponse(BaseModel):
    answer: str
    citations: list[Citation] = []
    refused: bool = False
    reason: str | None = None
    trace_id: str | None = None


class UploadResponse(BaseModel):
    document_id: str
    status: str
    notice: str | None = (
        None  # shown to the patient: a repeat upload, or a report naming someone else
    )


class StatusResponse(BaseModel):
    status: str
    detail: str | None = None


class AnswerDraft(BaseModel):
    """What the model must return. Citations are chunk ids from the supplied context only."""

    supported: bool = Field(description="True only if the context answers the question")
    answer: str
    cited_chunk_ids: list[str] = []
