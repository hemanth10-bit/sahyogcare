"""Postgres access. Patient scope (S3) is set per transaction from the auth context.

Supabase's pooler runs in transaction mode, so a session-level SET would leak between clients;
set_config(..., true) is transaction-local and is the only form used here (ADR-15).
"""
import os
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

DEFAULT_URL = "postgresql://sahyog:sahyog@localhost:5432/sahyog"


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_URL)


@contextmanager
def conn() -> Iterator[psycopg.Connection]:
    """Plain, unscoped connection (commits on clean exit). For reference data such as doctors and slots."""
    # prepare_threshold=None: prepared statements break behind a transaction-mode pooler
    with psycopg.connect(database_url(), row_factory=dict_row, prepare_threshold=None) as c:
        yield c


@contextmanager
def patient_scoped_conn(patient_id: str) -> Iterator[psycopg.Connection]:
    """Open a transaction with app.patient_id set and the RLS role active; RLS then hides other patients' rows.

    patient_id must come from the auth context (get_patient_id), never from a prompt or model output.
    """
    with conn() as c, c.transaction():
        c.execute("set local role sahyog_app")  # policies target this role; superusers would bypass RLS
        c.execute("select set_config('app.patient_id', %s, true)", (str(patient_id),))
        yield c
