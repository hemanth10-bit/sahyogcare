"""LangGraph Postgres checkpointer factory (pins in pyproject; see the interrupt/resume repro)."""
from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.postgres import PostgresSaver

from services.agent.db import database_url


@contextmanager
def checkpointer(setup: bool = False) -> Iterator[PostgresSaver]:
    """Yield a PostgresSaver to compile graphs with at start-up. setup=True creates its tables."""
    with PostgresSaver.from_conn_string(database_url()) as saver:
        if setup:
            saver.setup()
        yield saver
