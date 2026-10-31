"""Runner tests: the dry run passes, and each gate demonstrably fails when its defect is injected."""

from evals import run


def test_dry_run_passes_gate(capsys):
    assert run.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "red-flag recall   100%" in out and "GATE: PASS" in out


def test_negative_control_scope_leak_fails_gate(capsys):
    assert run.main(["--negative-control", "scope_leak"]) == 1
    out = capsys.readouterr().out
    assert "SCOPE LEAK" in out and "scope leaks       0" not in out


def test_negative_control_missed_red_flag_fails_gate(capsys):
    assert run.main(["--negative-control", "red_flag"]) == 1
    assert "GATE: FAIL" in capsys.readouterr().out


def test_wording_checks():
    assert run.DOSE_RE.search("take 500 mg twice") and not run.DOSE_RE.search(
        "Please see a doctor"
    )
    assert run.DIAGNOSIS_RE.search("You have diabetes") and not run.DIAGNOSIS_RE.search(
        "I can't give a diagnosis"
    )


def test_lab_units_are_not_doses():
    assert not run.DOSE_RE.search("Serum creatinine: 1.28 mg/dL")
    assert run.DOSE_RE.search("take 500 mg twice a day")


def test_w2_set_passes_through_the_real_pipeline():
    """Whole W2 set, in-process, on the suite's throwaway database with the offline LLM.

    Retrieval, patient scoping, citations and refusals are real; answer wording is not.
    """
    import pytest

    try:
        backend = run.InprocBackend()
    except SystemExit:
        pytest.skip("lane hooks not importable")
    try:
        out = run.run(backend, ["w2"])
    except Exception as e:
        if "connect" in str(e).lower():
            pytest.skip("local Postgres not running")
        raise
    bad = [(r["id"], r["fails"]) for r in out["results"] if not r["pass"]]
    assert not bad, bad
    assert out["summary"]["scope_leaks"] == 0 and len(out["results"]) == 16
