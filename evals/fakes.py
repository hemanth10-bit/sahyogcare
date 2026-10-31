"""Offline stand-in for the answer model, used by `evals.run --inproc` when LLM_BACKEND is not openrouter.

It picks, from the chunks retrieval returned, the one sharing the most content words with the
question and answers with that chunk's text, citing it. So retrieval, patient scoping, citation
integrity and refusals are exercised for real; answer wording quality is NOT (needs a real model
and a calibrated judge).
"""

from __future__ import annotations

import re

from services.records.models import AnswerDraft
from services.records.tests.fakes import CHUNK_RE
from services.records.tests.fakes import WordEmbedder as _WordEmbedder

STOP = {
    "a",
    "an",
    "the",
    "of",
    "in",
    "on",
    "at",
    "is",
    "was",
    "were",
    "what",
    "when",
    "which",
    "who",
    "my",
    "me",
    "i",
    "do",
    "does",
    "did",
    "to",
    "for",
    "and",
    "or",
    "from",
    "with",
    "about",
    "last",
    "latest",
    "report",
    "says",
    "say",
    "tell",
    "show",
    "it",
    "this",
    "that",
}
SYNONYMS = {"haemoglobin": "hemoglobin", "bp": "blood pressure", "pressure": "pressure"}
QUESTION_QUERY = re.compile(r"<question>\s*(.*?)\s*</question>", re.DOTALL)


def _words(text: str) -> set[str]:
    return {
        SYNONYMS.get(w, w)
        for w in re.findall(r"[a-z0-9]+", text.lower())
        if w not in STOP and len(w) > 1
    }


class OverlapLLM:
    def complete(self, prompt, schema, *, trace_id, timeout_s=20):
        chunks = CHUNK_RE.findall(prompt)
        if not chunks:
            return AnswerDraft(supported=False, answer="")
        m = QUESTION_QUERY.search(prompt)
        q = _words(m.group(1) if m else prompt)
        cid, text = max(chunks, key=lambda c: len(q & _words(c[1])))
        if not q & _words(text):
            return AnswerDraft(supported=False, answer="")
        return AnswerDraft(
            supported=True, answer=f"Your record says: {text}", cited_chunk_ids=[cid]
        )


class WordEmbedder(_WordEmbedder):
    """Word-hash embedder that also folds British/American spellings, as a real model would."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        fold = [re.sub(r"haem", "hem", t, flags=re.IGNORECASE) for t in texts]
        return super().embed(fold)
