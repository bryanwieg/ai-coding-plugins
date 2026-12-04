"""O4: python3 -m pd.cli.plan_mode sketch, locate, score and rescore print and exit as plan-mode.py does."""

import json
from pathlib import Path
import subprocess
import sys

import pytest

from pd.rules import mode
from test_pd_plan_check import failures, old_tests

TESTS = Path(__file__).resolve().parents[1]
OLD_SCRIPT = TESTS.parent / "scripts" / "plan-mode.py"
SHIM = Path(__file__).resolve().parent / "fixtures" / "plan_mode_cli.py"
EXISTING = [{"kind": "function", "name": "check_rate", "shape": "check_rate(addr)", "path": "app/ratelimit.py"}]


def calibration_failures(module):
    failed = []
    for case in module.CASES:
        try:
            module.test_calibration_cases(case)
        except AssertionError as e:  # every case runs, so the report names each that fails
            failed.append(f"{case['request'][:40]}: {e!r}")
    return failed


@pytest.mark.xfail(strict=True, reason="04.2 and 04.3 write the scoring rules and the search")
def test_old_mode_scenarios(tmp_path, monkeypatch):
    mode_tests = old_tests("test_plan_mode")
    monkeypatch.setattr(mode_tests, "SCRIPT", SHIM)
    monkeypatch.setattr(mode_tests.plan_mode, "score", mode.score)
    assert failures(mode_tests, tmp_path) + calibration_failures(mode_tests) == []


def inputs(mode_tests, root):
    """The sketch, terms, form and plan of the old tests, written under root, each with its subcommand."""
    mode_tests.SCRIPT = OLD_SCRIPT
    mode_tests.plan(root, [mode_tests.st(1, [("app/new.py", "create")]), mode_tests.st(2, [("app/ratelimit.py", "edit")])],
                    EXISTING)
    files = {"sketch": mode_tests.sketch(lines="unsure"), "locate": {"request": "r", "terms": ["check_rate", "views"]},
             "score": mode_tests.form()}
    for cmd, data in files.items():
        (root / f"{cmd}.json").write_text(json.dumps(data))
    return [(cmd, root / f"{cmd}.json") for cmd in files] + [("rescore", root / "docs" / "plan")]


def outputs(script, runs, root):
    return [subprocess.run([sys.executable, str(script), cmd, str(path), "--repo", str(root)],
                           capture_output=True, text=True) for cmd, path in runs]


@pytest.mark.xfail(strict=True, reason="04.2 and 04.3 write the scoring rules and the search")
def test_same_mode_output(tmp_path):
    runs = inputs(old_tests("test_plan_mode"), tmp_path)
    pd_runs, old_runs = outputs(SHIM, runs, tmp_path), outputs(OLD_SCRIPT, runs, tmp_path)
    assert [(p.stdout, p.returncode) for p in pd_runs] == [(p.stdout, p.returncode) for p in old_runs]
