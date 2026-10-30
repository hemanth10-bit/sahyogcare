"""Schema invariants: S3 (RLS), S6 (signed notes immutable), idempotency, audit append-only, 1024-dim vectors."""
import os

import psycopg
import pytest

DB = os.environ.get("DATABASE_URL", "postgresql://sahyog:sahyog@localhost:5432/sahyog")
VEC = "[" + ",".join(["0.1"] * 1024) + "]"


@pytest.fixture
def conn():
    c = psycopg.connect(DB)
    yield c
    c.rollback()
    c.close()


def one(c, sql, *args):
    return c.execute(sql, args).fetchone()[0]


def two_patients(c):
    return [one(c, "insert into patient (name) values (%s) returning patient_id", n) for n in ("A", "B")]


def seed_doc(c, pid):
    doc = one(c, "insert into document (patient_id, type, uri) values (%s,'lab','x') returning doc_id", pid)
    c.execute("insert into doc_chunk (doc_id, patient_id, text, embedding) values (%s,%s,'t',%s)", (doc, pid, VEC))
    return doc


def test_rls_scopes_chunks_to_patient(conn):
    a, b = two_patients(conn)
    seed_doc(conn, a)
    seed_doc(conn, b)
    conn.execute("set local role sahyog_app")
    conn.execute("select set_config('app.patient_id', %s, true)", (str(a),))
    assert one(conn, "select count(*) from doc_chunk") == 1
    assert one(conn, "select count(*) from doc_chunk where patient_id = %s", b) == 0  # asking for B's rows yields nothing


def test_rls_unset_scope_sees_nothing(conn):
    a, _ = two_patients(conn)
    seed_doc(conn, a)
    conn.execute("set local role sahyog_app")
    assert one(conn, "select count(*) from doc_chunk") == 0
    assert one(conn, "select count(*) from document") == 0


def test_rls_blocks_insert_for_other_patient(conn):
    a, b = two_patients(conn)
    conn.execute("set local role sahyog_app")
    conn.execute("select set_config('app.patient_id', %s, true)", (str(a),))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("insert into document (patient_id, type, uri) values (%s,'lab','x')", (b,))


def test_embedding_must_be_1024_dims(conn):
    a, _ = two_patients(conn)
    doc = one(conn, "insert into document (patient_id, type, uri) values (%s,'lab','x') returning doc_id", a)
    with pytest.raises(psycopg.errors.DataException):
        conn.execute("insert into doc_chunk (doc_id, patient_id, text, embedding) values (%s,%s,'t','[1,2,3]')", (doc, a))


def booking_fixture(c):
    sp = one(c, "insert into specialty (name) values ('test-spec') returning specialty_id")
    cl = one(c, "insert into clinic (name, city, kind) values ('c','Pune','clinic') returning clinic_id")
    dr = one(c, "insert into doctor (specialty_id, clinic_id, name) values (%s,%s,'d') returning doctor_id", sp, cl)
    slot = one(c, "insert into slot (doctor_id, clinic_id, starts_at) values (%s,%s,now()) returning slot_id", dr, cl)
    return dr, slot


def test_idempotency_key_unique(conn):
    a, b = two_patients(conn)
    _, slot = booking_fixture(conn)
    conn.execute("insert into appointment (patient_id, slot_id, idempotency_key) values (%s,%s,'k1')", (a, slot))
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute("insert into appointment (patient_id, slot_id, idempotency_key) values (%s,%s,'k1')", (b, slot))


def test_signed_note_is_immutable(conn):
    a, _ = two_patients(conn)
    dr, slot = booking_fixture(conn)
    ap = one(conn, "insert into appointment (patient_id, slot_id, idempotency_key) values (%s,%s,'k2') returning appt_id", a, slot)
    enc = one(conn, "insert into encounter (appt_id, started_at) values (%s, now()) returning encounter_id", ap)
    note = one(conn, "insert into clinical_note (encounter_id, doctor_id, soap_json) values (%s,%s,'{}') returning note_id", enc, dr)
    conn.execute("update clinical_note set soap_json='{\"s\":1}' where note_id=%s", (note,))  # drafts may change
    conn.execute("update clinical_note set status='signed', signed_at=now(), hash='h' where note_id=%s", (note,))
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("update clinical_note set soap_json='{\"s\":2}' where note_id=%s", (note,))
    conn.rollback()


def test_signed_status_needs_signature_and_hash(conn):
    a, _ = two_patients(conn)
    dr, slot = booking_fixture(conn)
    ap = one(conn, "insert into appointment (patient_id, slot_id, idempotency_key) values (%s,%s,'k3') returning appt_id", a, slot)
    enc = one(conn, "insert into encounter (appt_id, started_at) values (%s, now()) returning encounter_id", ap)
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("insert into clinical_note (encounter_id, doctor_id, soap_json, status) values (%s,%s,'{}','signed')", (enc, dr))


def test_audit_is_append_only(conn):
    aid = one(conn, "insert into audit_event (actor, role, purpose, record, trace_id) values ('u','doctor','care','r','t') returning audit_id")
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("update audit_event set role='x' where audit_id=%s", (aid,))
    conn.rollback()
    aid = one(conn, "insert into audit_event (actor, role, purpose, record, trace_id) values ('u','doctor','care','r','t') returning audit_id")
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("delete from audit_event where audit_id=%s", (aid,))
