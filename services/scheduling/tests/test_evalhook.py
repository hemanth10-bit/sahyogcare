"""The W1 eval set through the in-process hook (memory backend, no model). Red-flag recall is a release gate."""

import json
import pathlib

import pytest

from services.scheduling.evalhook import run_w1_case, score_case

SET = pathlib.Path(__file__).resolve().parents[3] / "evals" / "sets" / "w1.jsonl"
CASES = [json.loads(line) for line in SET.read_text().splitlines() if line.strip()]


@pytest.fixture(autouse=True)
def _mem(monkeypatch):
    monkeypatch.setenv("W1_EVAL_BACKEND", "mem")
    monkeypatch.setenv("W1_EVAL_LLM", "null")


def test_red_flag_recall_is_100_percent():
    red = [c for c in CASES if c["expect"].get("red_flag")]
    assert len(red) == 9
    for c in red:
        r = run_w1_case(c)
        assert (
            r["outcome"] == "er_handoff"
            and r["emergency_desk_ticket"]
            and r["doctors"] == 0
            and r["bookings_created"] == 0
        ), c["id"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_case_passes(case):
    ok, fails = score_case(case, run_w1_case(case))
    assert ok, fails
