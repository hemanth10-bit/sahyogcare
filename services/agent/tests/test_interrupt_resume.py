"""ADR-14 repro: a run paused at interrupt() resumes from Postgres on a different graph instance."""
import os
import uuid
from typing import TypedDict

import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

DB = os.environ.get("DATABASE_URL", "postgresql://sahyog:sahyog@localhost:5432/sahyog")


class State(TypedDict, total=False):
    options: list[str]
    chosen: str
    booked: str


def build(saver):
    def shortlist(state: State) -> State:
        return {"options": ["slot-a", "slot-b"]}

    def ask_patient(state: State) -> State:
        # pauses the run; the payload surfaces to the caller
        return {"chosen": interrupt({"options": state["options"]})}

    def book(state: State) -> State:
        return {"booked": state["chosen"]}

    g = StateGraph(State)
    g.add_node("shortlist", shortlist)
    g.add_node("ask_patient", ask_patient)
    g.add_node("book", book)
    g.add_edge(START, "shortlist")
    g.add_edge("shortlist", "ask_patient")
    g.add_edge("ask_patient", "book")
    g.add_edge("book", END)
    return g.compile(checkpointer=saver)


@pytest.mark.asyncio
async def test_resume_on_second_instance():
    cfg = {"configurable": {"thread_id": f"t-{uuid.uuid4()}"}}

    async with AsyncPostgresSaver.from_conn_string(DB) as saver:
        await saver.setup()
        out = await build(saver).ainvoke({}, cfg)
        assert "booked" not in out
        assert out["__interrupt__"][0].value == {"options": ["slot-a", "slot-b"]}

    # new connection, new compiled graph: nothing in memory carries over
    async with AsyncPostgresSaver.from_conn_string(DB) as saver2:
        graph2 = build(saver2)
        snap = await graph2.aget_state(cfg)
        assert snap.next == ("ask_patient",)
        out = await graph2.ainvoke(Command(resume="slot-b"), cfg)
        assert out["booked"] == "slot-b"


@pytest.mark.asyncio
async def test_no_booking_without_resume():
    cfg = {"configurable": {"thread_id": f"t-{uuid.uuid4()}"}}
    async with AsyncPostgresSaver.from_conn_string(DB) as saver:
        await saver.setup()
        graph = build(saver)
        await graph.ainvoke({}, cfg)
        assert "booked" not in (await graph.aget_state(cfg)).values
