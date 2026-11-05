"""Runs the 40 W3 cases through the real scribe service against the local database (offline drafter)."""

import os

import psycopg
import pytest

from evals import w3

CASES = w3.load()


@pytest.fixture(scope="module", autouse=True)
def database():
    url = os.environ.get("DATABASE_URL", "")
    try:
        psycopg.connect(url, connect_timeout=3).close()
    except psycopg.Error:
        pytest.skip(
            "local Postgres not running (docker compose -f infra/docker-compose.yml up -d)"
        )
    from data.seed import seed

    seed(url)
    yield
    from services.agent.db import conn

    with conn() as c:
        w3.wipe(c)


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_case(case):
    from services.agent.db import conn

    with conn() as c:
        w3.wipe(c)
    problems = w3.run_case(case)
    assert not problems, problems
