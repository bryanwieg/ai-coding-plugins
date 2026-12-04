import importlib.util
import json
from pathlib import Path

import pytest

from pd.data import plan, records, settings

PLUGIN = Path(__file__).resolve().parents[2]
PLANS = PLUGIN.parents[1] / ".ai-scratchpad" / "plans"
FIXTURE = Path(__file__).parent / "fixtures" / "plan"


def old_script(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), PLUGIN / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def stage_files():
    """The fixture plan's stage files and those of the repository's plans, when it holds any."""
    found = list(FIXTURE.glob("[0-9][0-9]-*/[0-9][0-9].*.json"))
    found += [p for p in PLANS.glob("*/[0-9][0-9]-*/[0-9][0-9].*.json") if "plugin-" not in str(p)]
    return sorted(found)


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
        "helpers": [helper, {"name": "b", "rules": "use b", "forbid": []}], "limits": {"statements": 20, "nesting": 2}})
    write(tmp_path / "plan" / "build.json", {"helpers": [{"name": "a", "rules": "use a2", "forbid": []}],
                                             "limits": {"statements": 30}, "premium_reviser": False})
    old = old_script("practice_settings")
    loaded = settings.load_settings(str(tmp_path), str(tmp_path / "plan"))
    assert loaded == old.load_settings(str(tmp_path), str(tmp_path / "plan"))
    assert loaded["helpers"][0] == {**helper, "rules": "use a2", "forbid": []}
    assert loaded["limits"] == {"statements": 30, "nesting": 2} and loaded["premium_reviser"] is False
    assert settings.load_settings(str(tmp_path), None) == old.load_settings(str(tmp_path), None)
    assert settings.load_settings(str(tmp_path / "none"), None) == {"helpers": [], "limits": {}, "reference": [], "premium_reviser": True, "fail_level": "high"}
    write(tmp_path / "plan" / "build.json", {"limits": {"lines": 3}})
    with pytest.raises(ValueError, match=r"build\.json: limits\.lines"):
        settings.load_settings(str(tmp_path), str(tmp_path / "plan"))
    write(tmp_path / "plan" / "build.json", {"helpers": [{"name": "c", "rules": "r"}]})
    with pytest.raises(ValueError, match=r"build\.json: helpers\[0\]\.forbid"):
        settings.load_settings(str(tmp_path), str(tmp_path / "plan"))


def check_parity():
    plan_check, load = old_script("plan-check"), old_script("load")
    paths = ["tests/a.py", "src/test_b.py", "x_test.go", "y.test.ts", "conftest.py", "src/a.py", "testing/a.py"]
    for path in stage_files():
        stage = json.loads(path.read_text())
        assert records.brief_hash(stage["brief"]) == plan_check.brief_hash(stage["brief"]), path
        assert records.stage_status(stage) == plan_check.stage_status(stage), path
        paths += [f["path"] for f in stage["brief"].get("files", [])]
    for p in paths:
        assert plan.is_test(p) == load.is_test(p), p


def test_records_and_settings(tmp_path):
    check_attempts()
    check_halts()
    check_settings(tmp_path)
    check_parity()
