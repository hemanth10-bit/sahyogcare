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
