"""call_inputs gives each call the inline items and context.md run-phase.py gives it, over fixture records."""
import json
import re

from pathlib import Path
from types import SimpleNamespace

import pytest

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


def handoff_item(folder, lines, failed=False):
    """A handoff.json item written by the call in folder, relative to the plan folder."""
    label = folder.rsplit("/", 1)[1].split("-", 1)[1]
    return {"folder": folder, "label": label, "phase": folder.split("/")[1][:2], "stage": label.rsplit("-", 1)[-1],
            "model": "m", "effort": "high", "commit": "c0", "failed": failed, "lines": lines}


# the captures' handoff headers predate the call number keep_handoff has added since
NUMBERS = {name.split("-", 1)[1]: name.split("-")[0] for calls in HANDOFFS.values() for name in calls}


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
            (folder / "handoff.json").write_text(json.dumps(handoff_item(f"runs/{work}/{folder.name}", [text],
                                                                         " " in call)))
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
    assert set(record) == {"items", "handoffs", "reference"}
    assert all(x["name"] and x["source"] for x in record["items"])
    assert all(x["title"] and x["source"] for x in record["reference"])
    lines, reference, handoffs = prompt_inputs(record, kind, sid)
    assert lines[-1].endswith(handoffs)
    return lines, reference


def captured(c, key, base, check=""):
    """The old output stored under key, with the fixture's repository, the plugin, its base commit and check filled in."""
    text = json.dumps(OLD[key])
    for token, value in (("{top}", c.top), ("{plugin}", str(PLUGIN)), ("{base}", base), ("{check}", check)):
        text = text.replace(token, json.dumps(value)[1:-1])
    return json.loads(re.sub(r"Handoff from ([\w.-]+)", lambda m: f"{m[0]} (call {NUMBERS[m[1]]})", text))


def test_inputs_match(tmp_path):
    c = fixture(tmp_path)
    base = git(tmp_path / "repo", "rev-parse", "HEAD").strip()
    check = f"- Check command: `PYTHONPATH={PLUGIN} python3 -P -m pd.cli.build_check checks {c.pdir} 02.1`"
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
             (f"- Earlier commit: `{'0' * 40}` built this stage from an earlier brief; rebuild it against the brief "
              "in the packet"), *captured(c, "previous", base), patch, check, "- Stage packet:", "", split]
    assert unloaded_call(rendered(c, "02.1", "build", [patch])) == unloaded_call((built, reference))
    assert built[3:5] == ["- Previous try failed: check failed", "  - test -f src/two.txt\n    no two\n    at all"]

    fixed = captured(c, "fixed", base, check)
    at = fixed.index(check)
    assert unloaded_call(rendered(c, "02.1", "fix", [*fixed[1:at], patch])) == unloaded_call(
        ([*fixed[:at], patch, check, *fixed[at + 1:]], reference))

    guides = (f"- The plugin's guides (absolute paths): `{PLUGIN}/skills/plan-in-phases` holds revising.md and the "
              f"field guides; the plan check is `PYTHONPATH={PLUGIN} python3 -P -m pd.cli.plan_check`; the repository is "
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


def test_handoffs_gathered_from_handoff_json(tmp_path):
    c = fixture(tmp_path)
    # an older run's handoff.md, with no handoff.json, is not read
    old = Path(c.plan_dir) / "runs/02-docs/20260102T000000Z/02-fix-02.1"
    old.mkdir()
    (old / "handoff.md").write_text("Handoff from fix-02.1:\nonly markdown\n")
    (Path(c.pdir) / "phase.md").write_text("# Phase 02: docs\n")
    gathered = ["runs/01-demo/20260101T000000Z/02-review", "runs/01-demo/20260101T000000Z/03-fix-01.1",
                "runs/02-docs/20260102T000000Z/01-build-02.1", "runs/02-docs/20260103T000000Z/01-build-02.1"]
    for sid, kind in (("02.1", "build"), ("02.1", "fix"), ("02.1", "revise"), (None, "prepare"), (None, "conformance")):
        record = call_inputs(c, sid, kind, ["- Problem: p"])
        assert [h["folder"] for h in record["handoffs"]] == gathered, kind
        assert [h["failed"] for h in record["handoffs"]] == [False, False, False, True]
        assert [h["phase"] for h in record["handoffs"]] == ["01", "01", "02", "02"]
        assert all(x["name"] and x["source"] for x in record["items"])
        lines, reference, _ = prompt_inputs(record, kind, sid)
        assert "only markdown" not in "\n".join(lines) + (reference or "")
    record = call_inputs(c, "02.1", "build", [])
    assert [(x["title"], bool(x["source"])) for x in record["reference"]] == [
        ("Decisions", True), ("Notes", True), ("Handoffs", True)]
    assert call_inputs(c, None, "structure", ["- y"])["handoffs"] == []


def test_handoff_caps_at_rendering():
    lines = [f"line {n}" for n in range(60)]
    failed = handoff_item("runs/02-docs/w/03-build-01.1", lines, True)
    texts = [f"Handoff from build-02.1 (call {n:02d}):\n" + "\n".join(["x"] * 40) for n in range(1, 9)]
    many = [handoff_item(f"runs/02-docs/w/{n:02d}-build-02.1", ["x"] * 40) for n in range(1, 9)]
    other = handoff_item("runs/01-demo/w/01-build-01.1", ["of one"])
    record = {"items": [{"name": "packet", "source": "s", "text": "packet"}], "handoffs": [], "reference": []}
    _, _, shown = prompt_inputs({**record, "handoffs": [failed]}, "build", "02.1")
    assert shown.split("\n\n", 2)[2].splitlines() == [
        "Handoff from build-01.1 (call 03) (failed try):", *lines[:50], "(10 more lines cut)"]
    # a stage call inlines its own phase's handoffs only, the newest under 150 lines
    found, _, shown = prompt_inputs({**record, "handoffs": [other, *many[4:]]}, "build", "02.1")
    assert found == ["packet" + shown] and "of one" not in shown
    assert shown == "\n\nHandoffs from earlier sessions:\n\n" + "\n\n".join(
        ["(1 earlier handoffs dropped to keep them under 150 lines)", *texts[5:]])
    # a review or prepare call every handoff, under 300 lines
    for kind in ("conformance", "prepare"):
        _, _, shown = prompt_inputs({**record, "handoffs": many}, kind, None)
        assert shown == "\n\nHandoffs from earlier sessions:\n\n" + "\n\n".join(
            ["(1 earlier handoffs dropped to keep them under 300 lines)", *texts[1:]])


def test_writer_inputs_carry_the_send_back_lines(tmp_path):
    c = fixture(tmp_path)
    c.settings, c.git = {}, SimpleNamespace(changed_since=lambda base: [], tracked=list)
    sent = "- The last report's problems: no new test is named x"
    assert rendered(c, None, "test-writer", [sent])[0][-1].startswith(sent)


@pytest.mark.parametrize("kind, sid", [("build", "02.1"), ("fix", "02.1"), ("revise", "02.1"), ("prepare", None),
                                       ("conformance", None), ("structure", None), ("reuse", None),
                                       ("test-writer", None)])
def test_conventions_line_follows_the_file(tmp_path, kind, sid):
    c = fixture(tmp_path)
    c.settings, c.git = {}, SimpleNamespace(changed_since=lambda base: [], tracked=list)
    (Path(c.pdir) / "phase.md").write_text("# Phase 02\n")

    def lines():
        return [x["text"] for x in call_inputs(c, sid, kind, [])["items"] if x["name"] == "conventions"]

    assert lines() == []
    (Path(c.top) / "CONVENTIONS.md").write_text("# Conventions\n")
    assert lines() == [f"- Conventions: `{c.top}/CONVENTIONS.md`"]
