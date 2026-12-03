import json
import os
from pathlib import Path
import subprocess
import sys

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
PHASE = {"brief": {"role": "r", "why": "w", "how": "h", "before": "b", "after": "a", "assumptions": [],
                   "test_budget": "1 s", "notes": []}, "record": {}}
PLAN = {"format": 2, "description": "Demo", "goal": "g", "why": "w",
        "size": {"verdict": "full", "evidence": ["a shared contract"]},
        "outcomes": [{"id": "O1", "title": "t", "observable": "it works", "how_to_check": "run it",
                      "sources": [{"doc": "spec", "section": "Goals", "quote": "it works"}]}],
        "decisions": [], "existing": [],
        "phases": [{"phase": "01", "dir": "01-work", "name": "work", "kind": "work", "depends_on": []},
                   {"phase": "02", "dir": "02-docs", "name": "docs", "kind": "docs", "depends_on": ["01"]}]}
OUTCOME_TEST = {"test": "tests/test_a.py::test_a", "kind": "outcome", "action": "writes", "proves": "p",
                "outcome": "O1"}
SCAFFOLD = "def scaffold(path, size):\n    return None\n"


def stage(kind, order, path, lines, provides=(), uses=(), tests=()):
    return {"brief": {"revision": 1, "title": kind, "kind": kind, "order": order,
                      "files": [{"path": path, "action": "create" if order == "first" else "edit", "role": "r",
                                 "lines": lines}] + [{"path": t["test"].split("::")[0], "action": "create",
                                                     "role": "the outcome test", "lines": "under 30"} for t in tests],
                      "provides": list(provides), "uses": list(uses), "goal": "g",
                      "context": {"builds_on": [], "code_read": [], "design": []}, "behaviour": [],
                      "external_inputs": [], "tests": list(tests), "done_when": ["it works"], "checks": ["true"],
                      "out_of_scope": [], "model_basis": dict.fromkeys("JRCKPVS", 0)},
            "record": {}}


def write_plan(root, stages):
    files = {"plan.json": PLAN, "01-work/phase.json": PHASE, "02-docs/phase.json": PHASE,
             "02-docs/02.1.json": stage("docs", "after 01.2", "README.md", "under 30"), **stages}
    for name, data in files.items():
        (root / "plan" / name).parent.mkdir(parents=True, exist_ok=True)
        (root / "plan" / name).write_text(json.dumps(data))


def plan_check(root, first_kind, built=False):
    contract = {"kind": "function", "name": "scaffold", "shape": "scaffold(path, size) -> None", "used_by": ["01.2"]}
    first = stage(first_kind, "first", "app/a.py", "30-150", provides=[contract])
    write_plan(root, {"01-work/01.1.json": {**first, "record": {"commit": "abc1234"} if built else {}},
                      "01-work/01.2.json": stage("internals", "after 01.1", "app/a.py", "under 30", uses=["scaffold"],
                                                         tests=[OUTCOME_TEST])})
    p = subprocess.run([sys.executable, SCRIPTS / "plan-check.py", str(root / "plan"), "--repo", str(root)],
                       capture_output=True, text=True)
    return p.returncode, [json.loads(x) for x in p.stdout.splitlines()][:-1]


def test_layers_and_small_stage(tmp_path):
    (tmp_path / "README.md").write_text("readme\n")
    code, rows = plan_check(tmp_path, "internals")
    assert code == 1 and [x["level"] for x in rows if x["kind"] == "layers"] == ["error"], rows
    assert [(x["where"].split("/")[0], x["level"]) for x in rows if x["kind"] == "small-stage"] == [
        ("01.2", "warning")], rows
    for first_kind, built in (("skeleton+interfaces", False), ("internals", True)):
        code, rows = plan_check(tmp_path, first_kind, built)
        assert not [x for x in rows if x["kind"] == "layers"], (first_kind, built, rows)
    # a small scaffold stage that opens the phase is not flagged; the small internals stage still is
    first = stage("skeleton+interfaces", "first", "app/a.py", "under 30",
                  provides=[{"kind": "function", "name": "scaffold", "shape": "scaffold(path, size) -> None", "used_by": []}])
    write_plan(tmp_path, {"01-work/01.1.json": first,
                          "01-work/01.2.json": stage("internals", "after 01.1", "app/a.py", "under 30", uses=["scaffold"],
                                                     tests=[OUTCOME_TEST])})
    p = subprocess.run([sys.executable, SCRIPTS / "plan-check.py", str(tmp_path / "plan"), "--repo", str(tmp_path)],
                       capture_output=True, text=True)
    small = [json.loads(x)["where"] for x in p.stdout.splitlines()[:-1] if json.loads(x)["kind"] == "small-stage"]
    assert small == ["01.2"], p.stdout


def measured(root, kind):
    """build-check.py checks of a stage of KIND that adds a function ignoring its parameters, called by nothing."""
    root.mkdir()
    write_plan(root, {"01-work/01.1.json": stage(kind, "first", "app/mock.py", "under 30")})
    for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "base"]):
        subprocess.run(["git", "-C", str(root), *args], env={**os.environ, **GIT_ENV}, check=True)
    run = [sys.executable, SCRIPTS / "build-check.py"]
    subprocess.run([*run, "start", "plan/01-work"], cwd=root, capture_output=True, check=True)
    (root / "app").mkdir()
    (root / "app" / "mock.py").write_text(SCAFFOLD)
    p = subprocess.run([*run, "checks", "plan/01-work", "01.1"], cwd=root, capture_output=True, text=True)
    lines = [x.split("] ", 1)[1] for x in p.stderr.splitlines() if x.startswith("[measure-01.1] {")]
    return {(f["kind"], f.get("metric")) for f in map(json.loads, lines)}


def test_scaffold_findings_dropped(tmp_path):
    scaffold_kinds = ("residue", "unused_param"), ("unreferenced", "references")
    assert set(scaffold_kinds) <= measured(tmp_path / "internals", "internals")
    assert not set(scaffold_kinds) & measured(tmp_path / "scaffold", "skeleton+interfaces")


def test_small_phase(tmp_path):
    # two work phases: 01 estimated at 90 non-test lines merges into 02 (200); a built 01 is left alone
    phases = [{"phase": "01", "dir": "01-work", "name": "small", "kind": "work", "depends_on": []},
              {"phase": "02", "dir": "02-more", "name": "big", "kind": "work", "depends_on": []},
              {"phase": "03", "dir": "03-docs", "name": "docs", "kind": "docs", "depends_on": ["01", "02"]}]
    for built in (False, True):
        small = stage("internals", "first", "app/a.py", "30-150")
        files = {"plan.json": {**PLAN, "phases": phases}, "01-work/phase.json": PHASE, "02-more/phase.json": PHASE,
                 "03-docs/phase.json": PHASE, "01-work/01.1.json": {**small, "record": {"commit": "abc1234"} if built else {}},
                 "02-more/02.1.json": stage("internals", "first", "app/b.py", "over 150", tests=[OUTCOME_TEST]),
                 "03-docs/03.1.json": stage("docs", "first", "README.md", "under 30")}
        root = tmp_path / str(built)
        for name, data in files.items():
            (root / "plan" / name).parent.mkdir(parents=True, exist_ok=True)
            (root / "plan" / name).write_text(json.dumps(data))
        (root / "README.md").write_text("readme\n")
        p = subprocess.run([sys.executable, SCRIPTS / "plan-check.py", str(root / "plan"), "--repo", str(root)],
                           capture_output=True, text=True)
        rows = [json.loads(x) for x in p.stdout.splitlines()][:-1]
        found = [(x["where"], x["level"]) for x in rows if x["kind"] == "small-phase"]
        assert found == ([] if built else [("01", "error")]), rows
        if not built:
            assert "merge it into phase 02" in next(x["msg"] for x in rows if x["kind"] == "small-phase")


def test_check_later(tmp_path):
    # 01.1's check greps app/b.py, which 01.2 edits after it: a fix of 01.1 would rerun it on 01.2's change
    contract = {"kind": "function", "name": "scaffold", "shape": "scaffold(path, size) -> None", "used_by": ["01.2"]}
    first = stage("skeleton+interfaces", "first", "app/a.py", "30-150", provides=[contract])
    first["brief"]["checks"] = ["grep -q scaffold app/a.py", "grep -q 'run' app/b.py"]
    second = stage("internals", "after 01.1", "app/b.py", "30-150", uses=["scaffold"], tests=[OUTCOME_TEST])
    write_plan(tmp_path, {"01-work/01.1.json": first, "01-work/01.2.json": second})
    p = subprocess.run([sys.executable, SCRIPTS / "plan-check.py", str(tmp_path / "plan"), "--repo", str(tmp_path)],
                       capture_output=True, text=True)
    rows = [json.loads(x) for x in p.stdout.splitlines()[:-1]]
    assert [(x["where"], x["level"]) for x in rows if x["kind"] == "check-later"] == [("01.1", "warning")], rows
    assert "app/b.py" in next(x["msg"] for x in rows if x["kind"] == "check-later")
