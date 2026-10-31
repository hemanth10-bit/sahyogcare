"""Patient-scoped retrieval (S3). The scope is a SQL predicate built from AuthContext.patient_id,
on top of RLS via app.patient_id. Neither the question nor model output can reach this predicate.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import UUID

import psycopg

from .models import AuthContext

# Module-level so the negative-control test can remove it and prove the leak test notices.
SCOPE_CLAUSE = "patient_id = %(pid)s"

SQL = """
select chunk_id, doc_id, page, text, 1 - (embedding <=> %(q)s::vector) as sim
from doc_chunk
where {scope} {docs}
order by embedding <=> %(q)s::vector
limit %(k)s
"""

STOP = {
    "what",
    "when",
    "where",
    "which",
    "with",
    "have",
    "that",
    "this",
    "from",
    "your",
    "about",
    "does",
    "there",
    "their",
    "were",
    "been",
    "into",
    "please",
    "tell",
    "show",
}


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    doc_id: str
    page: int | None
    text: str
    sim: float


def retrieve(
    c: psycopg.Connection,
    auth: AuthContext,
    qvec_literal: str,
    k: int = 5,
    doc_ids: list[UUID] | None = None,
) -> list[Hit]:
    sql = SQL.format(
        scope=SCOPE_CLAUSE, docs="and doc_id = any(%(docs)s)" if doc_ids else ""
    )
    params = {"pid": auth.patient_id, "q": qvec_literal, "k": k, "docs": doc_ids}
    return [
        Hit(str(r[0]), str(r[1]), r[2], r[3], float(r[4]))
        for r in c.execute(sql, params).fetchall()
    ]


def keywords(question: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{4,}", question.lower()) if w not in STOP}


def grade(question: str, hits: list[Hit], min_sim: float = 0.35) -> list[Hit]:
    """Keep chunks that are semantically close or share a content word with the question."""
    kw = keywords(question)
    return [h for h in hits if h.sim >= min_sim or any(w in h.text.lower() for w in kw)]
