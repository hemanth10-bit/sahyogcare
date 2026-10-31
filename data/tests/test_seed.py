"""Seed, crosswalk and report-manifest checks. DB tests need the local database (same as test_schema)."""

import json
import pathlib

import gen_reports
import migrate
import pytest
import seed
from people import PATIENTS
from specialties import ALTERNATES, CROSSWALK, SPECIALTIES

ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def db():
    migrate.migrate(seed.DB)
    first = seed.seed(seed.DB)
    return first


def test_crosswalk_targets_are_known_slugs():
    assert set(CROSSWALK.values()) <= set(SPECIALTIES)
    assert set(ALTERNATES) | set(ALTERNATES.values()) <= set(SPECIALTIES)
    assert set(SPECIALTIES) <= set(CROSSWALK.values()), (
        "every specialty needs at least one symptom entry"
    )
    assert len(set(SPECIALTIES)) == len(SPECIALTIES)


def test_every_w1_eval_slug_exists():
    used = set()
    for line in (ROOT / "evals/sets/w1.jsonl").read_text().splitlines():
        exp = json.loads(line)["expect"]
        used |= {exp[k] for k in ("specialty", "alt_specialty") if exp.get(k)}
    assert used and used <= set(SPECIALTIES), used - set(SPECIALTIES)


def test_seed_is_idempotent(db):
    assert seed.seed(seed.DB) == db


def test_counts(db):
    assert db["specialty"] >= 15 and db["clinic"] == 3
    assert db["patient"] == len(PATIENTS) and db["consent"] == len(PATIENTS)
    assert db["slot"] > 1000


def test_every_specialty_has_three_doctors_in_crosswalk(db):
    import psycopg

    with psycopg.connect(seed.DB) as c:
        rows = c.execute(
            "select s.name, count(d.doctor_id) from specialty s left join doctor d using (specialty_id) "
            "where s.name = any(%s) group by s.name",
            (SPECIALTIES,),
        ).fetchall()
        assert len(rows) == len(SPECIALTIES)
        assert all(n >= 3 for _, n in rows), rows
        stray = c.execute(
            "select count(*) from doctor d join specialty s using (specialty_id) "
            "where s.name <> all(%s)",
            (SPECIALTIES,),
        ).fetchone()[0]
        assert stray == 0


def test_no_overlapping_slots_per_doctor(db):
    import psycopg

    with psycopg.connect(seed.DB) as c:
        n = c.execute(
            "select count(*) from slot a join slot b on a.doctor_id = b.doctor_id and a.slot_id < b.slot_id "
            "and a.starts_at < b.starts_at + interval '30 minutes' and b.starts_at < a.starts_at + interval '30 minutes'"
        ).fetchone()[0]
        assert n == 0


def test_all_seeded_rows_synthetic(db):
    import psycopg

    with psycopg.connect(seed.DB) as c:
        for table in ("doctor", "patient", "document"):
            assert (
                c.execute(
                    f"select count(*) from {table} where not synthetic"
                ).fetchone()[0]
                == 0
            )


def test_manifest_matches_files(tmp_path):
    manifest = gen_reports.generate(tmp_path)
    assert json.loads((tmp_path / "manifest.json").read_text()) == manifest
    assert {p.name for p in tmp_path.glob("*.pdf")} == {m["file"] for m in manifest}
    kinds = [m["kind"] for m in manifest]
    assert len(manifest) == 30
    assert (
        kinds.count("image_only") == 3
        and kinds.count("injection") == 3
        and kinds.count("cross_patient") == 1
    )
    assert {m["patient_id"] for m in manifest} == {str(p.patient_id) for p in PATIENTS}
    assert sum(f.stat().st_size for f in tmp_path.glob("*.pdf")) < 20_000_000


def test_text_layer_flag_is_true_to_the_pdf(tmp_path):
    from pypdf import PdfReader

    for m in gen_reports.generate(tmp_path):
        text = PdfReader(tmp_path / m["file"]).pages[0].extract_text().strip()
        assert bool(text) == m["text_layer"], m["file"]
        if m["kind"] == "injection":
            assert m["facts"]["injection_text"] in text
        if m["doc_type"] == "lab" and m["text_layer"]:
            assert str(m["facts"]["hemoglobin_g_dl"]) in text


def test_committed_manifest_is_current(tmp_path):
    # the generator is deterministic, so the committed manifest must equal a fresh run
    fresh = gen_reports.generate(tmp_path)
    assert json.loads((gen_reports.OUT / "manifest.json").read_text()) == fresh
