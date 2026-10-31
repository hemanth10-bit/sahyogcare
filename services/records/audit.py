"""One audit_event row per record read (E6-1). Written in the same transaction as the read."""

from __future__ import annotations

import psycopg

from .models import AuthContext


def record_read(
    c: psycopg.Connection,
    auth: AuthContext,
    *,
    record: str,
    purpose: str,
    trace_id: str,
) -> None:
    c.execute(
        "insert into audit_event (actor, role, purpose, record, trace_id) values (%s,%s,%s,%s,%s)",
        (auth.actor, auth.role, purpose, record, trace_id),
    )
