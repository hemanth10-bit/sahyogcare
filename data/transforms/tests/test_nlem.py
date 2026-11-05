"""NLEM 2022 transform: the parser on a small sample, and checks on the committed CSV."""

import csv
from pathlib import Path

from data.transforms.nlem import FIELDS, parse_text

CSV = Path(__file__).resolve().parents[2] / "reference/nlem_2022_medicines.csv"

SAMPLE = """
1.2-Local Anaesthetics
 Medicine Level of Healthcare Dosage form(s) and strength(s)
 1.2.1 Bupivacaine S,T Injection 0.25 % Injection 0.5 %
 1.2.2 Lignocaine* P,S,T Topical forms 2-5 % Injection 1 %
THE GAZETTE OF INDIA : EXTRAORDINARY [PART II—SEC. 3(ii)]
 4.2 Specific Medicine Level of Healthcare Dosage form(s) and strength(s) 4.2.1 Atropine P,S,T Injection 0.6 mg/mL
 18.3.1.6 Metformin P,S,T Tablet 500 mg Tablet 1000 mg
"""


def test_parser_reads_entries_levels_forms_and_sections():
    rows = {r["nlem_no"]: r for r in parse_text(SAMPLE)}
    assert (
        rows["1.2.1"]["medicine"] == "Bupivacaine" and rows["1.2.1"]["levels"] == "S,T"
    )
    assert rows["1.2.1"]["section"] == "Local Anaesthetics"
    assert rows["1.2.2"]["medicine"] == "Lignocaine"  # footnote star dropped
    assert rows["1.2.2"]["forms_and_strengths"] == "Topical forms 2-5 % Injection 1 %"
    assert "GAZETTE" not in rows["1.2.2"]["forms_and_strengths"]  # page header removed
    assert (
        rows["4.2.1"]["medicine"] == "Atropine"
    )  # sub-heading glued before it is dropped
    assert rows["18.3.1.6"]["medicine"] == "Metformin"  # four-level numbers


def test_committed_csv_is_a_plausible_nlem():
    rows = list(csv.DictReader(CSV.open()))
    assert list(rows[0]) == FIELDS
    assert len({r["nlem_no"] for r in rows}) == len(rows)  # numbers unique
    names = {r["medicine"].lower() for r in rows}
    assert len(names) >= 370  # the Gazette list has 384 medicines (PIB, 13 Sep 2022)
    for needle in (
        "paracetamol",
        "amoxicillin",
        "metformin",
        "amlodipine",
        "atorvastatin",
        "azithromycin",
        "cetirizine",
        "pantoprazole",
    ):
        assert any(needle in n for n in names), needle
    assert all(set(r["levels"].split(",")) <= {"P", "S", "T"} for r in rows)
    assert not any(
        "Level of Healthcare" in r["medicine"] + r["forms_and_strengths"] for r in rows
    )
    assert not any("GAZETTE" in r["forms_and_strengths"] for r in rows)
