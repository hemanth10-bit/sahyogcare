"""Test harness: a throwaway database per session (migrated from data/migrations) so tests never touch dev data."""

from __future__ import annotations

import os
import pathlib
import sys
import uuid

import psycopg
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

ADMIN = os.environ.get(
    "DATABASE_URL", "postgresql://sahyog:sahyog@localhost:5432/sahyog"
)


@pytest.fixture(scope="session")
def dburl():
    name = "w2_test_" + uuid.uuid4().hex[:8]
    try:
        admin = psycopg.connect(ADMIN, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip(
            "local Postgres not running (docker compose -f infra/docker-compose.yml up -d)"
        )
    admin.execute(f"create database {name}")
    base, _, _ = ADMIN.rpartition("/")
    url = f"{base}/{name}"
    from data.migrate import migrate

    migrate(url)
    old = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    from services.records import schema

    schema.ensure_schema()
    yield url
    if old is None:
        os.environ.pop("DATABASE_URL", None)
    else:
        os.environ["DATABASE_URL"] = old
    admin.execute(f"drop database {name} with (force)")
    admin.close()


@pytest.fixture
def fakes(dburl):
    from services.records import deps
    from services.records.tests.fakes import ExtractiveLLM, WordEmbedder

    llm, emb = ExtractiveLLM(), WordEmbedder()
    deps.override(llm=llm, embedder=emb)
    yield llm, emb
    deps.reset()


@pytest.fixture
def admin_conn(dburl):
    c = psycopg.connect(dburl, autocommit=True)
    yield c
    c.close()


@pytest.fixture
def patients(admin_conn):
    """Two committed synthetic patients, A and B."""
    ids = [
        admin_conn.execute(
            "insert into patient (name) values (%s) returning patient_id", (n,)
        ).fetchone()[0]
        for n in ("Test A", "Test B")
    ]
    return ids
