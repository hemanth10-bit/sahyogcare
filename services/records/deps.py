"""Seams to the shared modules built by other lanes (services/agent/{db,llm,embed}.py).

Imported lazily so this package works before those land. The local DB fallback sets the same
role and app.patient_id the shared one is specified to, so RLS is exercised either way.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from uuid import UUID

import psycopg
from psycopg.rows import tuple_row

_overrides: dict[str, object] = {}


def db_url() -> str:
    return os.environ.get(
        "DATABASE_URL", "postgresql://sahyog:sahyog@localhost:5432/sahyog"
    )


def override(**kw: object) -> None:
    """Tests and the eval hook inject fakes here (keys: llm, embedder, db)."""
    _overrides.update(kw)


def reset() -> None:
    _overrides.clear()


def _shared_db():
    if "db" in _overrides:
        return _overrides["db"]
    try:
        from services.agent import db
    except ImportError:
        return None
    return db


@contextlib.contextmanager
def conn() -> Iterator[psycopg.Connection]:
    shared = _shared_db()
    if shared is None:
        with psycopg.connect(db_url()) as c:
            yield c
    else:
        with shared.conn() as c:
            c.row_factory = (
                tuple_row  # shared helper yields dict rows; this package indexes tuples
            )
            yield c


@contextlib.contextmanager
def patient_scoped_conn(patient_id: UUID | str) -> Iterator[psycopg.Connection]:
    shared = _shared_db()
    if shared is None:
        with psycopg.connect(
            db_url()
        ) as c:  # commits on clean exit, rolls back on error
            c.execute("set local role sahyog_app")
            c.execute(
                "select set_config('app.patient_id', %s, true)", (str(patient_id),)
            )
            yield c
    else:
        with shared.patient_scoped_conn(str(patient_id)) as c:
            c.row_factory = tuple_row
            yield c


def llm():
    if "llm" in _overrides:
        return _overrides["llm"]
    from services.agent.llm import get_llm_client

    return get_llm_client()


def embedder():
    if "embedder" in _overrides:
        return _overrides["embedder"]
    from services.agent.embed import get_embedder

    return get_embedder()
