"""Consent check. Expiry is enforced on expires_at, never on a stored status (MEMORY 2026-10-29).

Only needed when the actor is not the patient. No caregiver flow exists in Core, so the API never
builds such a context; this is the single row check that flow would call.
"""

from __future__ import annotations

from uuid import UUID

import psycopg


def has_valid_consent(
    c: psycopg.Connection, patient_id: UUID, grantee_id: UUID, scope: str = "LABS"
) -> bool:
    row = c.execute(
        "select 1 from consent where patient_id = %s and grantee_id = %s and scope = %s and expires_at > now() limit 1",
        (patient_id, grantee_id, scope),
    ).fetchone()
    return row is not None
