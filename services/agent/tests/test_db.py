"""Needs the local database (docker compose up; data/migrate.py). Skipped when it is unreachable."""
import uuid

import psycopg
import pytest

from services.agent.db import conn, database_url, patient_scoped_conn

VEC = "[" + ",".join(["0.1"] * 1024) + "]"


@pytest.fixture(scope="module", autouse=True)
def _db():
    try:
        with psycopg.connect(database_url(), connect_timeout=2) as c:
            c.execute("select 1 from document limit 0")
    except psycopg.Error as e:
        pytest.skip(f"database not available: {type(e).__name__}")


def test_scoped_conn_sets_app_patient_id_transaction_locally():
    pid = str(uuid.uuid4())
    with patient_scoped_conn(pid) as c:
        assert c.execute("select current_setting('app.patient_id') as v").fetchone()["v"] == pid
    with conn() as c:  # pooler-safe: the setting must not outlive the transaction
        assert c.execute("select current_setting('app.patient_id', true) as v").fetchone()["v"] in (None, "")


def test_scoped_conn_hides_other_patients_rows():
    with conn() as c:
        a, b = (c.execute("insert into patient (name) values ('scope-test') returning patient_id").fetchone()["patient_id"]
                for _ in range(2))
        for p in (a, b):
            d = c.execute("insert into document (patient_id, type, uri) values (%s,'lab','x') returning doc_id",
                          (p,)).fetchone()["doc_id"]
            c.execute("insert into doc_chunk (doc_id, patient_id, text, embedding) values (%s,%s,'t',%s)", (d, p, VEC))
    try:
        with patient_scoped_conn(str(a)) as c:
            rows = c.execute("select patient_id from doc_chunk where patient_id in (%s, %s)", (a, b)).fetchall()
            assert [r["patient_id"] for r in rows] == [a]
    finally:
        with conn() as c:
            c.execute("delete from document where patient_id in (%s,%s)", (a, b))
            c.execute("delete from patient where patient_id in (%s,%s)", (a, b))
