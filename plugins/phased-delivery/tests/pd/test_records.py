import json
from pathlib import Path

import pytest

from pd.data import files, plan, records, settings

FIXTURE = Path(__file__).parent / "fixtures" / "plan"
REPO = Path(__file__).resolve().parents[4]
RULE = {"files": "a/*.py", "tests": "tests/test_a.py"}


def attempt(fix, result, commit="", **extra):
    return {"n": 9, "fix": fix, "tool": "claude", "model": "m", "why": "", "commit": commit, **extra, "result": result}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1) + "\n")


def check_attempts():
    stage = {"brief": {"revision": 2}, "record": {"attempts": [
        attempt(False, "failed", revision=1), attempt(False, "error"), attempt(True, "accepted", "abc"),
        attempt(False, "accepted", revision=2)]}}
    before = json.dumps(stage)
    built = records.add_attempt(stage, attempt(False, "failed", checks=[]))
    added = built["record"]["attempts"][-1]
    assert json.dumps(stage) == before
    assert list(added) == ["revision", "n", "fix", "tool", "model", "why", "commit", "checks", "result"]
    assert (added["revision"], added["n"], added["checks"]) == (2, 3, [])
    assert records.add_attempt(built, attempt(True, "failed"))["record"]["attempts"][-1]["n"] == 1
    assert records.add_attempt(built, attempt(False, "error"))["record"]["attempts"][-1]["n"] == 0
    pinned = records.pin_revision(stage)
    assert pinned["record"]["revisions"] == {"2": records.brief_hash(stage["brief"])}
    assert records.pin_revision(pinned) is pinned
    ran = records.add_run({"record": {}}, {"stage": "review"})
    assert records.add_run(ran, {"stage": "revise"})["record"]["runs"] == [{"stage": "review"}, {"stage": "revise"}]


def check_halts():
    phase = {"brief": {}, "record": {"status": "building"}}
    halt = {"step": "build", "stage": "01.2", "reason": "stalled", "detail": "no output", "next": "rerun"}
    raised = records.set_halt(phase, halt, "T1")
    assert raised["record"] == {"status": "building", "halt": halt, "halts": [
        {"step": "build", "stage": "01.2", "reason": "stalled", "detail": "no output", "raised": "T1",
         "cleared": None}]}
    cleared = records.set_halt(raised, None, "T2")
    assert cleared["record"]["halt"] is None
    assert [(h["raised"], h["cleared"]) for h in cleared["record"]["halts"]] == [("T1", "T2")]
    again = records.set_halt(records.set_halt(cleared, halt, "T3"), None, "T4")
    assert [(h["raised"], h["cleared"]) for h in again["record"]["halts"]] == [("T1", "T2"), ("T3", "T4")]
    assert records.set_halt(again, None, "T5")["record"]["halts"] == again["record"]["halts"]
    assert records.set_halt(phase, None, "T1")["record"] == {"status": "building", "halt": None}
    entries = [{"index": 0, "status": "open", "pass": "conformance", "round": 1}]
    assert records.set_findings(phase, entries)["record"] == {"status": "building", "findings": entries}


def check_settings(tmp_path):
    helper = {"name": "a", "rules": "use a", "forbid": ["x\\("], "interface": {"where": "w", "shows": "s"}}
    write(tmp_path / ".phased-delivery" / "helpers.json", {
        "helpers": [helper, {"name": "b", "rules": "use b", "forbid": []}], "limits": {"statements": 20, "nesting": 2},
        "check_rules": [RULE]})
    write(tmp_path / "plan" / "build.json", {"helpers": [{"name": "a", "rules": "use a2", "forbid": []}],
                                             "limits": {"statements": 30}, "premium_reviser": False,
                                             "check_rules": [{"files": "b/*", "tests": "tests/test_b.py"}]})
    loaded = settings.load_settings(str(tmp_path), str(tmp_path / "plan"))
    assert loaded == {"helpers": [{"name": "a", "rules": "use a2", "forbid": [], "interface": {"where": "w", "shows": "s"}},
                                  {"name": "b", "rules": "use b", "forbid": []}],
                      "limits": {"statements": 30, "nesting": 2}, "reference": [], "premium_reviser": False,
                      "fail_level": "high", "check_rules": [RULE, {"files": "b/*", "tests": "tests/test_b.py"}], "linters": []}
    assert loaded["helpers"][0] == {**helper, "rules": "use a2", "forbid": []}
    assert loaded["limits"] == {"statements": 30, "nesting": 2} and loaded["premium_reviser"] is False
    assert settings.load_settings(str(tmp_path), None) == {
        "helpers": [helper, {"name": "b", "rules": "use b", "forbid": []}], "limits": {"statements": 20, "nesting": 2},
        "reference": [], "premium_reviser": True, "fail_level": "high", "check_rules": [RULE], "linters": []}
    assert settings.load_settings(str(tmp_path / "none"), None) == {"helpers": [], "limits": {}, "reference": [], "premium_reviser": True, "fail_level": "high", "check_rules": [], "linters": []}
    assert settings.load_settings(str(REPO), None)["check_rules"] == [
        {"files": "plugins/*/skills/*.md", "tests": "plugins/phased-delivery/tests/test_guides.py"}]
    write(tmp_path / "plan" / "build.json", {"limits": {"lines": 3}})
    with pytest.raises(ValueError, match=r"build\.json: limits\.lines"):
        settings.load_settings(str(tmp_path), str(tmp_path / "plan"))
    write(tmp_path / "plan" / "build.json", {"helpers": [{"name": "c", "rules": "r"}]})
    with pytest.raises(ValueError, match=r"build\.json: helpers\[0\]\.forbid"):
        settings.load_settings(str(tmp_path), str(tmp_path / "plan"))
    for rules in ({"files": "a/*", "tests": "t"}, [{"files": "a/*"}], [{"files": "a/*", "tests": 1}]):
        write(tmp_path / "plan" / "build.json", {"check_rules": rules})
        with pytest.raises(ValueError, match=r"build\.json: check_rules"):
            settings.load_settings(str(tmp_path), str(tmp_path / "plan"))


def check_parity():
    """The fixture stage's hash and status, and which paths are test files, as plan-check.py and load.py gave."""
    stage = json.loads(next(FIXTURE.glob("[0-9][0-9]-*/[0-9][0-9].*.json")).read_text())
    assert records.brief_hash(stage["brief"]) == "917e4f05c721c7e5418d53e07e85a922faeaec01c4bdfa013b679bf51abafc82"
    assert records.stage_status(stage) == "done"
    paths = {"tests/a.py": True, "src/test_b.py": True, "x_test.go": True, "y.test.ts": True, "conftest.py": True,
             "src/a.py": False, "testing/a.py": False, "plugins/phased-delivery/pd/__init__.py": False}
    for path, want in paths.items():
        assert plan.is_test(path) == want, path
    lint = {"kind": "lint", "file": "a.sh", "line": 2, "name": "", "metric": "shellcheck", "value": 1, "limit": 0,
            "level": "medium", "edited": True, "detail": "note: Double quote [SC2086]"}
    linted = {**stage, "record": {**stage["record"], "attempts": [
        {**stage["record"]["attempts"][0], "measured": [lint]}]}}
    assert files.validate(stage, plan.schema("stage")) == []
    assert files.validate(linted, plan.schema("stage")) == []


def test_records_and_settings(tmp_path):
    check_attempts()
    check_halts()
    check_settings(tmp_path)
    check_parity()
