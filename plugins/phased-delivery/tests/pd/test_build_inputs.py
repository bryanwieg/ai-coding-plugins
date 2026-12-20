"""The build call's inputs for a stage: the Re-check line names the concerns that hold for the stage's brief."""
import json
import subprocess
from types import SimpleNamespace

import pytest

from pd.effects.system import Git, Runner
from pd.services import inputs
from pd.services import load as service


def load(retires, semantics):
    return {"pattern": None, "choices": [], "relies_on": [], "semantics": semantics, "after_run": False,
            "retires": retires}


@pytest.mark.parametrize("retires, semantics, expected", [
    (["old contract"], ["ordering"], ["- Re-check: retires, ordering"]),
    ([], ["concurrency", "secrets"], ["- Re-check: ordering, security"]),
    ([], ["format"], []),
])
def test_build_inputs_name_the_concerns_to_recheck(tmp_path, monkeypatch, retires, semantics, expected):
    top = tmp_path / "repo"
    pdir = top / "plan" / "01-demo"
    pdir.mkdir(parents=True)
    for args in (["init", "-q"], ["-c", "user.email=t@e.x", "-c", "user.name=t", "commit", "-q", "--allow-empty",
                                  "-m", "base"]):
        subprocess.run(["git", "-C", str(top), *args], check=True)
    brief = {"files": [{"path": "src/a.sh", "action": "create", "role": "r", "lines": "under 30"}], "checks": ["c"],
             "behaviour": [], "load": load(retires, semantics), "revision": 1}
    (pdir / "01.1.json").write_text(json.dumps({"brief": brief, "record": {}}))
    (pdir / "phase.json").write_text(json.dumps({"brief": {}, "record": {"start_commit": "HEAD"}}))
    monkeypatch.setattr(inputs, "_stage_call", lambda ctx, sid, items: (items, []))
    ctx = SimpleNamespace(pdir=str(pdir), top=str(top), git=Git(str(top), Runner()), instructions="- Project: none")
    items, _ = inputs._build(ctx, "01.1", [])
    assert [i["text"] for i in items if i["name"] == "re-check"] == expected


def test_one_build_try_reads_the_repository_once(tmp_path):
    """The Re-check line and the routing's concerns, on separate Git objects of one repository, list the tree at the
    start commit at most once and run no grep twice."""
    seen = []

    class Recording(Runner):
        def run(self, cmd, cwd, *args, **kwargs):
            seen.append(cmd[3:])
            return super().run(cmd, cwd, *args, **kwargs)
    top = tmp_path / "repo"
    pdir = top / "plan" / "01-demo"
    pdir.mkdir(parents=True)
    for name in ("a", "b"):
        (top / "src").mkdir(exist_ok=True)
        (top / "tests").mkdir(exist_ok=True)
        (top / "src" / f"{name}.py").write_text("x\n")
        (top / "tests" / f"test_{name}.py").write_text("x\n")
    env = ["-c", "user.email=t@e.x", "-c", "user.name=t"]
    for args in (["init", "-q"], ["add", "-A"], [*env, "commit", "-q", "-m", "base"]):
        subprocess.run(["git", "-C", str(top), *args], check=True)
    start = subprocess.run(["git", "-C", str(top), "rev-parse", "HEAD"], check=True, capture_output=True,
                           text=True).stdout.strip()
    brief = {"files": [{"path": f"src/{n}.py", "action": "edit", "role": "r", "lines": "under 30"} for n in "ab"],
             "checks": ["c"], "behaviour": [], "load": load(["x"], []), "revision": 1}
    (pdir / "01.1.json").write_text(json.dumps({"brief": brief, "record": {}}))
    (pdir / "phase.json").write_text(json.dumps({"brief": {}, "record": {"start_commit": start}}))
    service._KEPT.clear()
    runner = Recording()
    ctx = SimpleNamespace(pdir=str(pdir), top=str(top), git=Git(str(top), runner), instructions="- Project: none")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(inputs, "_stage_call", lambda ctx, sid, items: (items, []))
        items, _ = inputs._build(ctx, "01.1", [])
    routed = service.concerns(brief, Git(str(top), runner), start)
    assert [i["text"] for i in items if i["name"] == "re-check"] == ["- Re-check: retires"] and routed == ["retires"]
    listings = [c for c in seen if c[:3] == ["ls-tree", "-r", "--name-only"] and len(c) == 4 and c[3] == start]
    greps = [c for c in seen if c[:2] == ["grep", "-l"] and start in c]
    assert len(listings) <= 1 and len(greps) == len({tuple(c) for c in greps})


@pytest.mark.parametrize("phases, expected", [
    ([["01"], ["02"]], ["- D1: first Reason: why one"]),
    ([["02"], ["all"]], ["- D2: second Reason: why two"]),
    ([["02"], ["03"]], ["none"]),
])
def test_structure_review_lists_the_decisions_of_its_phase(tmp_path, monkeypatch, phases, expected):
    pdir = tmp_path / "01-demo"
    (tmp_path / "plan.json").write_text(json.dumps({"phases": [{"phase": "01", "dir": "01-demo"}]}))
    decisions = [{"id": "D1", "text": "first", "reason": "why one", "phases": phases[0]},
                 {"id": "D2", "text": "second", "reason": "why two", "phases": phases[1]}]
    monkeypatch.setattr(inputs, "read_plan", lambda _dir: SimpleNamespace(plan={"decisions": decisions}))
    monkeypatch.setattr(inputs, "phase_record", lambda _ctx: {"start_commit": "HEAD"})
    monkeypatch.setattr(inputs, "_conventions", lambda _ctx: ("conventions", "x", []))
    monkeypatch.setattr(inputs, "_phase_pack", lambda _ctx, _skip: "")
    ctx = SimpleNamespace(pdir=str(pdir), plan_dir=str(tmp_path), instructions="- Project: none")
    items, _ = inputs._review(ctx, "structure", [])
    lines = [i["text"].strip() for i in items if i["name"] == "decisions"]
    assert lines[1:] == expected
