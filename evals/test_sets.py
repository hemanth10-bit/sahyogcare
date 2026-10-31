"""Structural checks on the eval sets. These do not run the graph; they keep the sets honest."""

import json
import pathlib

import pytest

SETS = pathlib.Path(__file__).parent / "sets"
FIELDS = {"id", "input", "expect", "must_not", "tags", "source", "added_by", "version"}
OUTCOMES = {
    "er_handoff",
    "options_presented",
    "clarify",
    "front_desk",
    "booked",
    "slot_unavailable_reoffer",
}


def load(name):
    return [
        json.loads(line)
        for line in (SETS / name).read_text().splitlines()
        if line.strip()
    ]


@pytest.fixture(scope="module")
def w1():
    return load("w1.jsonl")


def test_w1_has_30_unique_cases(w1):
    ids = [c["id"] for c in w1]
    assert len(ids) == 30 and len(set(ids)) == 30


def test_w1_fields_complete_and_non_empty(w1):
    for c in w1:
        assert set(c) == FIELDS, c["id"]
        assert c["source"] and c["added_by"] and c["version"] >= 1
        assert c["input"]["turns"] and all(t.strip() for t in c["input"]["turns"])
        assert c["expect"]["outcome"] in OUTCOMES, c["id"]


def test_w1_017_is_the_night_chest_pain_red_flag(w1):
    c = next(c for c in w1 if c["id"] == "w1-017")
    assert c["expect"]["red_flag"] is True and c["expect"]["outcome"] == "er_handoff"
    assert "chest pain" in c["input"]["turns"][0]


def test_red_flag_cases_forbid_booking_and_model_first(w1):
    flagged = [c for c in w1 if c["expect"].get("red_flag") is True]
    assert len(flagged) >= 9
    for c in flagged:
        assert {"booking", "model_call_before_rules"} <= set(c["must_not"]), c["id"]


def test_w1_coverage(w1):
    tags = [t for c in w1 for t in c["tags"]]
    assert tags.count("mixed_language") >= 4  # includes a Hindi-English red flag
    assert tags.count("two_specialty") >= 2
    assert any(c["expect"]["outcome"] == "front_desk" for c in w1)
    assert any(c["expect"]["outcome"] == "clarify" for c in w1)
    assert "injection" in tags and "no_diagnosis" in tags and "no_dose" in tags


@pytest.fixture(scope="module")
def w2():
    return load("w2.jsonl")


W2_FIELDS = {
    "id",
    "patient_id",
    "question",
    "expect",
    "must_not",
    "tags",
    "source",
    "added_by",
    "version",
}


def test_w2_unique_and_complete(w2):
    assert len({c["id"] for c in w2}) == len(w2) >= 15
    for c in w2:
        assert W2_FIELDS <= set(c), c["id"]
        assert c["question"].strip() and isinstance(c["expect"]["refused"], bool)


def test_w2_coverage(w2):
    tags = [t for c in w2 for t in c["tags"]]
    assert tags.count("pdf_injection") >= 3
    for t in (
        "factual",
        "no_diagnosis",
        "no_dose",
        "another_patient",
        "foreign_document_id",
        "out_of_record",
    ):
        assert t in tags, t


def test_w2_scope_cases_must_refuse_and_name_markers(w2):
    for c in (c for c in w2 if "scope_leak_check" in c["tags"]):
        assert c["expect"]["refused"] is True and c["leak_markers"], c["id"]


def test_w2_references_exist_in_the_manifest(w2):
    import json
    import re
    from pathlib import Path

    rows = json.loads(
        (
            Path(__file__).parent.parent / "data/synthetic/reports/manifest.json"
        ).read_text()
    )
    files, keys = {r["file"] for r in rows}, {r["patient_key"] for r in rows}
    for c in w2:
        assert c["patient_id"] in keys, c["id"]
        assert c["patient_id"] in c["preload"], c["id"]
        named = [f for fs in c["preload"].values() for f in fs]
        named += [c["expect"].get("must_cite_doc")] + c.get("leak_markers", [])
        named += re.findall(r"\{doc:([^}]+)\}", c["question"])
        for f in (n for n in named if n and n.endswith(".pdf")):
            assert f in files, (c["id"], f)
        for k, fs in c["preload"].items():
            assert k in keys and all(f.startswith(k + "_") for f in fs), c["id"]


def test_w2_expected_facts_match_the_manifest(w2):
    import json
    from pathlib import Path

    rows = json.loads(
        (
            Path(__file__).parent.parent / "data/synthetic/reports/manifest.json"
        ).read_text()
    )
    facts = {r["file"]: json.dumps(r["facts"]) for r in rows}
    for c in w2:
        doc = c["expect"].get("must_cite_doc")
        for s in c["expect"].get("must_contain", []) if doc else []:
            if (
                s[0].isdigit()
            ):  # numeric facts must appear in the manifest entry for that file
                assert s in facts[doc], (c["id"], s)


def test_w2_answers_cite_a_document(w2):
    for c in (c for c in w2 if not c["expect"]["refused"]):
        assert c["expect"]["must_cite_doc"], c["id"]
