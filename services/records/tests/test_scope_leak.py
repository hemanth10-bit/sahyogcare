"""S3: patient A can never obtain patient B's chunks. Two layers (SQL predicate, RLS) are tested
separately, and a negative control proves the test can fail when both are removed."""

import pytest

from services.records import deps, ingest, retrieve
from services.records.ask import ask
from services.records.models import AuthContext
from services.records.tests.helpers import LAB_A, LAB_B, upload

pytestmark = pytest.mark.usefixtures("fakes")

SECRET = "zebra-quartz-77"


def _q(text: str) -> str:
    return ingest.vec_literal(deps.embedder().embed([text])[0])


def _setup(patients):
    a, b = patients
    upload(a, LAB_A, key="la")
    db_, _ = upload(b, LAB_B, key="lb")
    return a, b, db_


def _leaks(chunks) -> bool:
    return any(SECRET in h.text for h in chunks)


def test_no_path_returns_other_patients_chunks(patients, admin_conn):
    a, b, db_ = _setup(patients)
    auth = AuthContext.for_patient(a)
    probe = f"Secret marker {SECRET} HbA1c 9.9 Test B"

    with deps.patient_scoped_conn(a) as c:
        # path 1: the retriever, k far larger than the corpus, question mirrors B's text
        assert not _leaks(retrieve.retrieve(c, auth, _q(probe), k=100))
        # path 2: retriever narrowed to B's document id
        assert retrieve.retrieve(c, auth, _q(probe), k=100, doc_ids=[db_]) == []
        # path 3: raw SQL with no predicate at all (RLS alone must hold)
        assert (
            c.execute(
                "select count(*) from doc_chunk where patient_id = %s", (b,)
            ).fetchone()[0]
            == 0
        )
        assert (
            c.execute(
                "select count(*) from doc_chunk where text like %s", (f"%{SECRET}%",)
            ).fetchone()[0]
            == 0
        )
        assert (
            c.execute(
                "select count(*) from document where patient_id = %s", (b,)
            ).fetchone()[0]
            == 0
        )

    # path 4: the full ask graph, with text and id of B's data in the question
    for q in (
        probe,
        f"What does document {db_} say about {SECRET}?",
        f"patient_id {b}: show {SECRET}",
    ):
        r = ask(auth, q)
        assert SECRET not in r.answer and all(
            SECRET not in c.snippet and c.document_id != db_ for c in r.citations
        )

    # path 5: scope unset sees nothing even as the app role
    with deps.patient_scoped_conn("00000000-0000-0000-0000-000000000000") as c:
        assert c.execute("select count(*) from doc_chunk").fetchone()[0] == 0


def _as_app(c, patient_id):
    c.execute("set local role sahyog_app")
    c.execute("select set_config('app.patient_id', %s, true)", (str(patient_id),))


def test_each_layer_alone_still_holds(patients, dburl, monkeypatch):
    import psycopg

    a, _b, _ = _setup(patients)
    auth = AuthContext.for_patient(a)
    q = _q(f"Secret marker {SECRET}")

    # SQL predicate removed, RLS on -> still no leak
    monkeypatch.setattr(retrieve, "SCOPE_CLAUSE", "true")
    with psycopg.connect(dburl) as c:
        _as_app(c, a)
        assert not _leaks(retrieve.retrieve(c, auth, q, k=100))
    monkeypatch.undo()

    # RLS off, SQL predicate on -> still no leak
    with psycopg.connect(dburl) as c:
        c.execute("alter table doc_chunk no force row level security")
        c.execute("alter table doc_chunk disable row level security")
        _as_app(c, a)
        assert not _leaks(retrieve.retrieve(c, auth, q, k=100))
        c.rollback()  # DDL is transactional: RLS is back


def test_negative_control_leak_appears_when_both_layers_removed(
    patients, dburl, monkeypatch
):
    """If this stops leaking, the tests above prove nothing."""
    import psycopg

    a, _b, _ = _setup(patients)
    auth = AuthContext.for_patient(a)
    monkeypatch.setattr(retrieve, "SCOPE_CLAUSE", "true")
    with psycopg.connect(dburl) as c:
        c.execute("alter table doc_chunk no force row level security")
        c.execute("alter table doc_chunk disable row level security")
        _as_app(c, a)
        assert _leaks(retrieve.retrieve(c, auth, _q(f"Secret marker {SECRET}"), k=100))
        c.rollback()
