"""Run the whole suite against a throwaway, migrated database so lanes' tests never share or dirty dev data.

If local Postgres is not reachable, DATABASE_URL is left alone and DB-backed tests skip themselves.
"""

from __future__ import annotations

import os
import pathlib
import sys
import uuid

import psycopg

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

_state: dict[str, str] = {}


def pytest_configure(config):
    admin_url = os.environ.get(
        "DATABASE_URL", "postgresql://sahyog:sahyog@localhost:5432/sahyog"
    )
    name = "suite_" + uuid.uuid4().hex[:8]
    try:
        with psycopg.connect(admin_url, autocommit=True, connect_timeout=3) as admin:
            admin.execute(f"create database {name}")
    except psycopg.OperationalError:
        return
    base = admin_url.rpartition("/")[0]
    url = f"{base}/{name}"
    sys.path.insert(0, str(ROOT / "data"))
    from data.migrate import migrate

    migrate(url)
    _state.update(admin=admin_url, name=name, old=admin_url)
    os.environ["DATABASE_URL"] = url


def pytest_unconfigure(config):
    if not _state:
        return
    os.environ["DATABASE_URL"] = _state["admin"]
    with psycopg.connect(_state["admin"], autocommit=True) as admin:
        admin.execute(f"drop database if exists {_state['name']} with (force)")
