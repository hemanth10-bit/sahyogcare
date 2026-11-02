"""The router's default checkpointer must be a real, persistent saver (found on Vercel, not by unit tests)."""

import asyncio

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from test_pg_repo import pytestmark  # noqa: F401  (skip if no database)

from services.scheduling.api import _default_checkpointer


def test_default_checkpointer_is_a_postgres_saver_not_a_context_manager():
    async def go():
        cp = await _default_checkpointer()
        try:
            return cp
        finally:
            pool = getattr(cp, "conn", None)
            if pool is not None and hasattr(pool, "close"):
                await pool.close()

    cp = asyncio.run(go())
    # Lane 1's factory is a sync @contextmanager; passing it to LangGraph raised TypeError in production.
    assert isinstance(cp, BaseCheckpointSaver)
    # MemorySaver is the silent fallback and loses state between serverless instances.
    assert not isinstance(cp, MemorySaver)
