"""call_inputs gives each call the inline items and context.md run-phase.py gives it, over fixture records."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

from test_run_throughs import PHASE_JSON, PLAN, PLAN_DIR, STAGES, git, stage

from pd.render.inputs import failed_patch_line, prompt_inputs
from pd.services.inputs import PLUGIN, call_inputs
from pd.services.run_context import planning

LOAD_NEEDS = re.compile(r"(?m)^(Load: .*?)span \d+, (.*?); needs \S+$")


def unloaded(text):
    """text with each Load line's span and needs, and each comprehension need, left out: pd counts only a stage's
    own substantive files as its modules."""
    return re.sub(r"comprehension:\d", "comprehension:_", LOAD_NEEDS.sub(r"\1\2", text))


# run-phase.py's and plan-check.py's outputs on fixture(), captured while those scripts held their bodies
OLD = json.loads((Path(__file__).parent / "fixtures" / "inputs_old.json").read_text())
DECISIONS = [{"id": "D1", "text": "Of one.", "reason": "r", "phases": ["01"]},
             {"id": "D2", "text": "Of two.", "reason": "r", "phases": ["02"]}]
FINDING = {"level": "high", "kind": "limit", "file": "src/two.txt", "line": 1, "name": "f", "metric": "statements",
           "value": 30, "limit": 25, "detail": "was 20"}
FAILED = {"revision": 1, "result": "failed", "why": "check failed", "measured": [FINDING],
          "checks": [{"cmd": "test -f src/two.txt", "exit": 1, "seconds": 0, "tail": "no two\nat all"}]}
HANDOFFS = {"01-demo/20260101T000000Z": {"01-build-01.1": "before the review", "02-review": "review summary",
                                         "03-fix-01.1": "after the review"},
            "02-docs/20260102T000000Z": {"01-build-02.1": "an earlier run's build"},
            "02-docs/20260103T000000Z": {"01-build-02.1 (failed try)": "two is missing"}}


def fixture(tmp_path):
    """Phase 02 depends on 01; 02.1 cites a file long enough that its inline pack is capped, and has a failed try."""
    repo, plan = tmp_path / "repo", tmp_path / "repo" / PLAN_DIR
    (repo / "src").mkdir(parents=True)
    (repo / "src/long.py").write_text("".join(f"value_{n} = '{'x' * 1000}'\n" for n in range(40)))
    (repo / "spec.md").write_text("Goals: one and two exist.\n")
    two = stage("Write two", "first", "src/two.txt")
    two["brief"]["context"]["code_read"] = [{"where": "src/long.py:1-40", "shows": "value_0", "fact": "values"}]
    two["record"] = {"commit": "0" * 40, "attempts": [FAILED]}
    phases = [{**PLAN["phases"][0], "kind": "work"},
              {"phase": "02", "dir": "02-docs", "name": "Docs", "kind": "docs", "depends_on": ["01"]}]
    noted = {**PHASE_JSON, "brief": {**PHASE_JSON["brief"], "notes": ["a note of 02"]}}
    files = {"plan.json": {**PLAN, "decisions": DECISIONS, "phases": phases}, "01-demo/phase.json": PHASE_JSON,
             **{f"01-demo/{sid}.json": s for sid, s in STAGES.items()}, "02-docs/phase.json": noted,
             "02-docs/02.1.json": two, "runs/.gitignore": "*\n"}
    for name, data in files.items():
        (plan / name).parent.mkdir(parents=True, exist_ok=True)
        (plan / name).write_text(data if isinstance(data, str) else json.dumps(data))
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "base")
    record = {"start_commit": git(repo, "rev-parse", "HEAD").strip(), "preexisting": ["src/old.txt"]}
    (plan / "02-docs/phase.json").write_text(json.dumps({**noted, "record": record}))
    for work, calls in HANDOFFS.items():
        for call, text in calls.items():
            folder = plan / "runs" / work / call.split(" ")[0]
            folder.mkdir(parents=True)
            label = folder.name.split("-", 1)[1] + (" (failed try)" if " " in call else "")
            (folder / "handoff.md").write_text(f"Handoff from {label}:\n{text}\n")
    return SimpleNamespace(plan_dir=str(plan), pdir=str(plan / "02-docs"), top=str(repo), planning=planning(),
                           work=str(plan / "runs/02-docs/20260103T000000Z"), instructions="- Project instructions: none")


def unloaded_call(found):
    """call_inputs' lines and reference with each stage packet's span and needs left out, as pd counts only a
    stage's own files as its modules."""
    lines, reference = found
    return [unloaded(line) for line in lines], reference and unloaded(reference)


def rendered(c, sid, kind, extra):
    """call_inputs' record of the call, checked for its keys, rendered through prompt_inputs: (lines, context.md)."""
    record = call_inputs(c, sid, kind, extra)
    assert set(record) == {"items", "handoffs", "reference"} and record["handoffs"] == []
    assert all(x["name"] and x["source"] for x in record["items"])
    assert all(x["title"] and x["source"] for x in record["reference"])
    lines, reference, handoffs = prompt_inputs(record, kind, sid)
    assert handoffs == ""
    return lines, reference


def captured(c, key, base, check=""):
    """The old output stored under key, with the fixture's repository, the plugin, its base commit and check filled in."""
    text = json.dumps(OLD[key])
    for token, value in (("{top}", c.top), ("{plugin}", str(PLUGIN)), ("{base}", base), ("{check}", check)):
        text = text.replace(token, json.dumps(value)[1:-1])
    return json.loads(text)


def test_inputs_match(tmp_path):
    c = fixture(tmp_path)
    base = git(tmp_path / "repo", "rev-parse", "HEAD").strip()
    check = f"- Check command: `PYTHONPATH={PLUGIN} python3 -m pd.cli.build_check checks {c.pdir} 02.1`"
    split, reference = captured(c, "split", base), captured(c, "reference", base)
    patch = failed_patch_line("/w/03-build-02.1/failed.patch")
    assert patch == "- Failed try's diff: `/w/03-build-02.1/failed.patch`"
    # the whole pack is inline, as pd's pack gives plan-check.py's text, and context.md holds no second copy
    pack = c.planning.pack(c.plan_dir, ["02.1"], c.top, "HEAD")
    assert pack == captured(c, "pack", base)
    assert "Left out (over the cap):\nnone" in split
    assert "Context pack:" not in reference
    assert "D2: Of two." in split and "D1: Of one." not in split and "D1: Of one." in reference
    assert "an earlier run's build" in split and "after the review" not in split
    assert "after the review" in reference and "before the review" not in reference

    built = [c.instructions, "- Anything else the brief links to: none",
             f"- Earlier commit: `{'0' * 40}` built this stage from an earlier brief; rebuild it against the brief "
             "in the packet", *captured(c, "previous", base), patch, check, "- Stage packet:", "", split]
    assert unloaded_call(rendered(c, "02.1", "build", [patch])) == unloaded_call((built, reference))
    assert built[3:5] == ["- Previous try failed: check failed", "  - test -f src/two.txt\n    no two\n    at all"]

    fixed = captured(c, "fixed", base, check)
    at = fixed.index(check)
    assert unloaded_call(rendered(c, "02.1", "fix", [*fixed[1:at], patch])) == unloaded_call(
        ([*fixed[:at], patch, check, *fixed[at + 1:]], reference))

    guides = (f"- The plugin's guides (absolute paths): `{PLUGIN}/skills/plan-in-phases` holds revising.md and the "
              f"field guides; the plan check is `PYTHONPATH={PLUGIN} python3 -m pd.cli.plan_check`; the repository is "
              f"`{c.top}`")
    head = [f"- Phase folder: `{c.pdir}`", "- Problem: p", c.instructions, guides]
    assert unloaded_call(rendered(c, "02.1", "revise", ["- Problem: p"])) == unloaded_call(
        ([*head, "- Stage packet:", "", split], reference))
    whole = captured(c, "context", base)
    assert rendered(c, None, "prepare", ["- Problem: p"]) == ([*head, "", whole], None)

    start = json.loads((tmp_path / "repo" / PLAN_DIR / "02-docs/phase.json").read_text())["record"]["start_commit"]
    review = [f"- Phase folder: `{c.pdir}`", f"- Diff of the phase: `git diff --function-context {start}`"]
    pre = "- Edits that were present before the phase and are not part of it: `src/old.txt`"
    # the conformance review gets phase.md and the handoffs, without Helpers and Headroom; the passes no handoffs
    (Path(c.pdir) / "phase.md").write_text("# Phase 02: docs\n")
    items, none = rendered(c, None, "conformance", ["- x"])
    assert none is None and items[:-1] == [*review, pre, c.instructions, "- x", "- The phase's phase.md:", "",
                                           "# Phase 02: docs\n"]
    assert "Helpers:" in whole and "Headroom:" in whole and "Helpers:" not in items[-1] and "Headroom:" not in items[-1]
    assert "after the review" in whole and items[-1].endswith(whole[whole.index("Changes since"):])
    items, none = rendered(c, None, "reuse", ["- y"])
    assert items[:-1] == [*review, c.instructions, "- y", ""] and whole.startswith(items[-1])
    assert "Headroom:" in items[-1] and "after the review" not in items[-1]
