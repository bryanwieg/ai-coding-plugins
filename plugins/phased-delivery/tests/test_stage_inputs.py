import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import stage_inputs  # noqa: E402

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
PHASE = {"brief": {"role": "r", "why": "w", "how": "h", "before": "b", "after": "a", "assumptions": [],
                   "test_budget": "1 s", "notes": []}, "record": {}}
PLAN = {"format": 2, "description": "Demo", "goal": "g", "why": "w",
        "size": {"verdict": "full", "evidence": ["two phases"]},
        "outcomes": [{"id": "O1", "title": "t", "observable": "it works", "how_to_check": "run it",
                      "sources": [{"doc": "spec", "section": "Goals", "quote": "it works"}]}],
        "decisions": [{"id": "D1", "text": "Only phase one decides this.", "reason": "r1", "phases": ["01"]},
                      {"id": "D2", "text": "Phase two decides this.", "reason": "r2", "phases": ["02"]},
                      {"id": "D3", "text": "Every phase decides this.", "reason": "r3", "phases": ["all"]}],
        "existing": [],
        "phases": [{"phase": "01", "dir": "01-one", "name": "one", "kind": "work", "depends_on": []},
                   {"phase": "02", "dir": "02-two", "name": "two", "kind": "work", "depends_on": ["01"]}]}


def stage(goal, files, provides, uses, cites):
    return {"brief": {"revision": 1, "title": goal, "kind": "internals", "order": "first",
                      "files": [{**f, "lines": "under 30"} for f in files], "provides": provides, "uses": uses,
                      "goal": goal, "context": {"builds_on": [], "code_read": cites, "design": []},
                      "behaviour": [], "external_inputs": [], "tests": [], "done_when": ["it works"],
                      "checks": ["true"], "out_of_scope": [], "model_basis": dict.fromkeys("JRCKPVS", 0)},
            "record": {}}


STAGES = {
    "01-one/01.1.json": stage("Write the helper.", [{"path": "app/helper.py", "action": "edit", "role": "r"}],
                              [{"kind": "function", "name": "helper", "shape": "helper(x: int) -> int",
                                "used_by": ["02.1"]}], [], []),
    "02-two/02.1.json": stage("Call the helper.", [{"path": "app/main.py", "action": "edit", "role": "r"}], [],
                              ["helper"], [{"where": "app/helper.py:1-2", "shows": "def helper", "fact": "f"}]),
}


@pytest.fixture
def plan(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "helper.py").write_text("def helper(x):\n    return x + 1\n")
    (tmp_path / "app" / "main.py").write_text("def main():\n    return 1\n")
    files = {"plan.json": PLAN, "01-one/phase.json": PHASE,
             "02-two/phase.json": {**PHASE, "brief": {**PHASE["brief"], "notes": ["Phase two's own note."]}},
             **STAGES}
    for name, data in files.items():
        (tmp_path / "plan" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "plan" / name).write_text(json.dumps(data))
    for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "base"]):
        subprocess.run(["git", "-C", str(tmp_path), *args], env={**os.environ, **GIT_ENV}, check=True)
    return tmp_path


@pytest.mark.xfail(strict=True, reason="split_inputs is a mock until 06.4")
def test_inline_and_reference(plan):
    handoffs = [("01", "Phase one handed this off."), ("02", "Phase two handed this off.")]
    split = stage_inputs.split_inputs(str(plan / "plan"), "02.1", str(plan), "HEAD", handoffs)
    folder = plan / "call"
    folder.mkdir()
    text, path = stage_inputs.write_inputs(str(folder), ["- Stage packet:", "", split])
    inline, reference = Path(path).read_text(), (folder / "context.md").read_text()
    assert text == inline
    for held in ("Call the helper.", "helper(x: int) -> int", "Phase two decides this.", "Every phase decides this.",
                 "Phase two's own note.", "Phase two handed this off.", "app/main.py", "return x + 1"):
        assert held in inline, held
    for left in ("Only phase one decides this.", "Phase one handed this off."):
        assert left not in inline, left
    assert "context.md" in inline
    for held in ("Only phase one decides this.", "Phase one handed this off.", "Phase two handed this off.",
                 "return x + 1"):
        assert held in reference, held
    lines = reference.splitlines()
    headings = [x[3:].strip() for x in lines if x.startswith("## ")]
    contents = "\n".join(lines[:lines.index(f"## {headings[0]}")]) if headings else ""
    assert len(headings) >= 3 and all(h in contents for h in headings), reference[:500]
