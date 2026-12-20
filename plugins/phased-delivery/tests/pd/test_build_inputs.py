"""The build call's inputs for a stage: the Re-check line names the concerns that hold for the stage's brief."""
import json
import subprocess
from types import SimpleNamespace

import pytest

from pd.effects.system import Git, Runner
from pd.services import inputs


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
