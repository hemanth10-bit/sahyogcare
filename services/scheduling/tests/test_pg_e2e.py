"""Shortlist from real SQL, pause at interrupt in the Postgres checkpointer, resume on a fresh graph + connection, book."""

import psycopg
from fakes import FakeLLM
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from test_pg_repo import (
    pytestmark,  # noqa: F401  (skip if no database)
    seeded,  # noqa: F401  (fixture)
)

from services.scheduling.graph import build_graph
from services.scheduling.repo import DB_URL, PgRepo


def test_end_to_end_with_postgres_checkpointer_and_new_graph_instance(seeded):  # noqa: F811
    cw = {seeded["spec"]: [(r"\bzzkneezz\b", 3)]}
    cfg = {
        "configurable": {
            "thread_id": f"t-{seeded['tag']}",
            "patient_id": seeded["patients"][2],
        }
    }
    with PostgresSaver.from_conn_string(DB_URL) as saver:
        saver.setup()
        out = build_graph(PgRepo(), FakeLLM(), saver, crosswalk=cw).invoke(
            {"turns": ["zzkneezz"], "session_id": "s", "trace_id": "tr"}, cfg
        )
        assert out["status"] == "shortlist" and len(out["options"]) == 3
    slot = out["options"][0]["slot_id"]
    with PostgresSaver.from_conn_string(DB_URL) as saver2:
        g2 = build_graph(PgRepo(), FakeLLM(), saver2, crosswalk=cw)
        assert g2.get_state(cfg).next == ("ask_patient",)
        done = g2.invoke(
            Command(
                resume={"slot_id": slot, "idempotency_key": f"e2e-{seeded['tag']}"}
            ),
            cfg,
        )
    assert done["status"] == "booked"
    with psycopg.connect(DB_URL) as c:
        assert (
            c.execute(
                "select count(*) from appointment where slot_id = %s", (slot,)
            ).fetchone()[0]
            == 1
        )
