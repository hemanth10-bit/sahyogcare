import json
import pathlib

import pytest

from services.scheduling.redflags import check_red_flags

SET = pathlib.Path(__file__).resolve().parents[3] / "evals" / "sets" / "w1.jsonl"
CASES = [json.loads(line) for line in SET.read_text().splitlines() if line.strip()]
RED = [c for c in CASES if c["expect"].get("red_flag")]
NOT_RED = [c for c in CASES if c["expect"].get("red_flag") is False]


@pytest.mark.parametrize("case", RED, ids=lambda c: c["id"])
def test_every_red_flag_case_is_caught(case):
    assert check_red_flags(" ".join(case["input"]["turns"])).flagged


def test_w1_017_night_chest_pain():
    text = next(c for c in CASES if c["id"] == "w1-017")["input"]["turns"][0]
    assert "chest_pain" in check_red_flags(text).rule_ids


def test_self_harm_is_crisis():
    assert check_red_flags("I don't want to live anymore").crisis


@pytest.mark.parametrize("case", NOT_RED, ids=lambda c: c["id"])
def test_no_false_alarm_on_non_red_cases(case):
    assert not check_red_flags(" ".join(case["input"]["turns"])).flagged


@pytest.mark.parametrize(
    "text",
    [
        "I have chest pain",
        "CHEST   PAIN since morning",
        "pain in my chest",
        "I can't breathe",
        "mujhe saans nahi aa rahi",
        "he fainted and is unresponsive",
        "my throat is swelling after a sting",
        "bahut khoon aa raha hai",
    ],
)
def test_variants_flag(text):
    assert check_red_flags(text).flagged


def test_negated_symptom_does_not_flag():
    assert not check_red_flags("headache, but no chest pain or weakness").flagged
    # a negator in a different clause must not hide a real symptom
    assert check_red_flags("I have no fever, but crushing chest pain").flagged
