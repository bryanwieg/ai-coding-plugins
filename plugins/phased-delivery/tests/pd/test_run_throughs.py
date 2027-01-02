import contextlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time
from unittest import mock

import pytest

from conftest import GIT_ENV, fake_env, refused_for_usage
from pd.cli import plan_check, plan_mode, run_phase, select_models
from pd.effects.sessions import try_lock
from pd.effects.system import Clock
from pd.services import run_context
from test_gate import strict_problems

PLUGIN = Path(__file__).resolve().parents[2]
TABLE = PLUGIN / "tests" / "fixtures" / "models.json"
PLAN_DIR = "docs/plan"
PHASE = PLAN_DIR + "/01-demo"


# one pair only, so no build steps up to another model
AVAILABLE = {"tool": "claude-code", "subagent_model_choice": "allowed",
             "models": [{"id": "gpt-9-sol", "efforts": ["high"], "match": "Model C"}]}

PLAN = {"format": 2, "description": "Demo", "goal": "one and two exist.", "why": "w",
        "size": {"verdict": "full", "evidence": ["two stages"]},
        "outcomes": [{"id": "O1", "title": "one", "observable": "one exists", "how_to_check": "read it",
                      "sources": [{"doc": "spec", "section": "Goals", "quote": "one and two exist"}]}],
        "decisions": [], "existing": [], "docs": {"spec": "spec.md"},
        "phases": [{"phase": "01", "dir": "01-demo", "name": "Demo", "kind": "docs", "depends_on": []}]}

BUILD = {"instructions": [], "subject_suffix": "", "trailers": [], "suite": ""}

PHASE_JSON = {"brief": {"role": "r", "why": "w", "how": "h", "before": "nothing.",
                        "after": "one and two exist.", "test_budget": "1 s", "notes": [],
                        # open, so the driver prepares the phase
                        "assumptions": [{"status": "open", "text": "t", "evidence": "e"}]},
              "record": {}}


def stage(title, order, path, check=None):
    return {"brief": {"revision": 1, "title": title, "kind": "docs", "order": order,
                      "files": [{"path": path, "action": "create", "role": "the file", "lines": "under 30"}],
                      "provides": [], "uses": [], "goal": title,
                      "context": {"builds_on": [], "code_read": [], "design": []},
                      "behaviour": [], "external_inputs": [], "tests": [], "done_when": ["it exists"],
                      "checks": [check or f"test -f {path}"], "out_of_scope": [],
                      "model_basis": dict.fromkeys("JRCKPVS", 0)},
            "record": {}}


STAGES = {
    "01.1": stage("Write one", "first", "src/one.txt", check="cat src/one.txt && echo warn >&2"),
    "01.2": stage("Write two", "after 01.1", "src/two.txt"),
}

VERIFIED = {"ran": ["the stage's check"], "read": [], "unverified": []}


def build_report(*paths):
    return {"result": "done", "reason": None, "files": [{"path": p, "change": "wrote it"} for p in paths],
            "done_when": [{"item": "it exists", "met": True, "how": "the check passed"}], "verified": VERIFIED,
            "deviations": [], "handoff": [], "process": None}


def revise_report(result, *paths):
    return {"result": result, "level": None, "reason": None, "files": [{"path": p, "change": "revised"} for p in paths],
            "verified": VERIFIED, "deviations": [], "handoff": [], "process": None}


REVISED_NOTHING = {"structured": revise_report("unchanged")}
BUILD_ONE = {"files": {"src/one.txt": "one\n"}, "structured": build_report("src/one.txt")}
BUILD_TWO = {"files": {"src/two.txt": "two\n"}, "structured": build_report("src/two.txt")}


def review_report(verdict, *findings):
    nulls = {"size": None, "kind": None, "level": None, "fix_paths": [], "removes": []}
    return {"structured": {"verdict": verdict, "findings": [{**nulls, **f} for f in findings], "stage_answers": [],
                           "handoff": [], "process": None}}


def review_step(findings=()):
    return review_report("ready", *findings)


def stage_review(*ids):
    items = [{"id": i, "verdict": "holds", "evidence": "the check passed"} for i in ids]
    return {"structured": {"verdict": "ready", "findings": [], "similar": [], "items": items, "handoff": [],
                           "process": None}}


REVIEW, STAGE_REVIEW = review_step(), stage_review("d1")
BRIEF_REVIEW = {"structured": {"brief_findings": [], "open_item_answers": []}}
HAPPY = [BRIEF_REVIEW, REVISED_NOTHING, BUILD_ONE, STAGE_REVIEW, BUILD_TWO, STAGE_REVIEW, REVIEW]


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV},
                          capture_output=True, text=True, check=True).stdout


def make_repo(tmp_path, stages=STAGES, plan=PLAN, more=None):
    """Files already in tmp_path/repo are kept and committed."""
    r = tmp_path / "repo"
    (r / "src").mkdir(parents=True, exist_ok=True)
    (r / PHASE).mkdir(parents=True)
    (r / "src/base.txt").write_text("base\n")
    (r / "spec.md").write_text("Goals: one and two exist.\n")
    files = {"plan.json": plan, "models-available.json": AVAILABLE, "build.json": BUILD,
             "01-demo/phase.json": PHASE_JSON, **{f"01-demo/{sid}.json": s for sid, s in stages.items()}, **(more or {})}
    for name, data in files.items():
        (r / PLAN_DIR / name).parent.mkdir(exist_ok=True)
        (r / PLAN_DIR / name).write_text(json.dumps(data))
    plan = r / PLAN_DIR
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        assert select_models.main([str(plan / "models-available.json"), "--table", str(TABLE),
                                   "--out", str(plan / "models.md")]) == 0
        assert plan_check.main([str(plan), "--repo", str(r)]) == 0  # and renders phase.md
    git(r, "init", "-q")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "base")
    return r


def drive(repo, steps, table=TABLE, phase=PHASE):
    env = {**fake_env(repo, steps), "PYTHONPATH": str(PLUGIN)}
    args = [str(x) for x in (phase, "--repo", repo, "--table", table, "--work", repo.parent / "work")]
    out, err = io.StringIO(), io.StringIO()
    with (mock.patch.dict(os.environ, env), contextlib.chdir(repo), contextlib.redirect_stdout(out),
          contextlib.redirect_stderr(err)):
        try:
            code = run_phase.main(args)
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1  # argparse exits 2; a message exits 1
    result = subprocess.CompletedProcess(args, code, out.getvalue(), err.getvalue())
    assert strict_problems(repo) == [], strict_problems(repo)
    return result


def calls(repo):
    path = repo.parent / "steps.json.calls"
    return len(path.read_text().splitlines()) if path.exists() else 0


def read(repo, name):
    return json.loads((repo / PHASE / name).read_text())


def halt(repo):
    found = read(repo, "phase.json")["record"].get("halt") or {}
    return found.get("reason"), found.get("stage")


def subjects(repo):
    return git(repo, "log", "--format=%s").splitlines()


def call_folders(work):
    return [p for p in sorted(work.iterdir(), key=lambda p: (len(p.name), p.name)) if p.is_dir()]


def call_inputs(work, label):
    return [(p / "inputs.md").read_text() for p in call_folders(work) if p.name.split("-", 1)[1] == label]


def built(result):
    assert result.returncode == 0, result.stdout + result.stderr


CONFORMANCE = {"type": "bug", "severity": "should-fix", "stage": "01.1", "file": "src/one.txt", "line": 1,
               "evidence": "e", "action": "fix"}


def call_labels(work):
    return [p.name.split("-", 1)[1] for p in sorted(call_folders(work), key=lambda p: int(p.name.split("-")[0]))]


def test_removes_contract_plan_gap(tmp_path):
    one = {"kind": "format", "name": "one", "shape": "src/one.txt's text", "used_by": ["disk"]}
    providing = {**STAGES["01.1"], "brief": {**STAGES["01.1"]["brief"], "provides": [one]}}
    repo = make_repo(tmp_path, {**STAGES, "01.1": providing})
    finding = {**CONFORMANCE, "type": "unneeded-code", "action": "remove", "fix_paths": ["src/one.txt"],
               "removes": ["one"]}
    reviewed = stage_review("c1", "d1")  # the contract 01.1 provides, then its done_when item
    result = drive(repo, [*HAPPY[:3], reviewed, *HAPPY[4:6], review_step(findings=[finding])])
    assert result.returncode == 10, result.stdout + result.stderr
    assert halt(repo) == ("plan-gap", "01.1") and read(repo, "phase.json")["record"]["halt"]["step"] == "fix"
    assert calls(repo) == 7
    assert {"index": 0, "status": "asked", "pass": "conformance", "round": 1} in read(repo, "phase.json")["record"][
        "findings"]


def fix_attempts(repo):
    return [x for x in read(repo, "01.1.json")["record"]["attempts"] if x["fix"]]


def refused_build_is_undone(tmp_path, refused, why):
    one = STAGES["01.1"]
    tested = {"path": "tests/test_one.py", "action": "create", "role": "its test", "lines": "under 30"}
    repo = make_repo(tmp_path, {"01.1": {**one, "brief": {**one["brief"], "files": [*one["brief"]["files"], tested]}}})
    (repo / "src/base.txt").write_text("the user's edit\n")
    adds = {"files": {"src/one.txt": "refused\n", **refused}, "structured": build_report("src/one.txt", *refused)}
    built(drive(repo, [BRIEF_REVIEW, REVISED_NOTHING, adds, BUILD_ONE, STAGE_REVIEW, REVIEW]))
    first, second = read(repo, "01.1.json")["record"]["attempts"]
    assert first["result"] == "failed" and first["why"].startswith(why), first
    assert second["result"] == "accepted", second
    committed = git(repo, "log", "--name-only", "--format=").splitlines()
    assert "src/one.txt" in committed and not {*refused} & {*committed}, committed
    assert not [p for p in refused if (repo / p).exists()]
    assert (repo / "src/base.txt").read_text() == "the user's edit\n"
    patch = next((repo.parent / "work").glob("*-build-01.1/failed.patch"))
    assert f"`{patch}`" in call_inputs(repo.parent / "work", "build-01.1")[1]
    assert all(f"+++ b/{p}" in patch.read_text() for p in refused)


def test_a_split_stage_builds_its_replacements_and_keeps_its_attempt_charge(tmp_path):
    work, = PLAN["phases"]
    docs = {"phase": "02", "dir": "02-docs", "name": "Docs", "kind": "docs", "depends_on": ["01"]}
    plan = {**PLAN, "phases": [{**work, "kind": "work"}, docs]}
    original = stage("Write both files", "first", "src/one.txt")
    original["brief"]["kind"] = "internals"
    original["brief"]["files"] += STAGES["01.2"]["brief"]["files"]
    repo = make_repo(tmp_path, {"01.1": original}, plan=plan, more={"02-docs/phase.json": PHASE_JSON})
    one = stage("Write one", "first", "src/one.txt")
    two = stage("Write two", "after 01.2", "src/two.txt")
    one["brief"]["kind"] = two["brief"]["kind"] = "internals"
    removed = f"{PHASE}/01.1.json"
    replacements = {f"{PHASE}/01.2.json": json.dumps(one), f"{PHASE}/01.3.json": json.dumps(two)}
    split = {"files": replacements, "run": [f"rm {removed}"],
             "structured": {**revise_report("revised", removed, *replacements), "decision_confirmed": False}}
    stopped = {**build_report(), "result": "stopped",
               "reason": {"needs": "split", "paths": [], "why": "two independent files"}}
    steps = [BRIEF_REVIEW, REVISED_NOTHING, {"structured": stopped, "cost": 0.25}, split, *HAPPY[2:]]
    result = drive(repo, steps)
    assert git(repo, "ls-tree", "-r", "--name-only", "HEAD", "src/one.txt", "src/two.txt").splitlines() == [
        "src/one.txt", "src/two.txt"], result.stderr
    assert not (repo / removed).exists()
    archived = [r for r in read(repo, "phase.json")["record"]["runs"] if r["stage"] == "split-attempt"]
    assert [r["tokens"] for r in archived] == [1125]
    assert [r["cost"] for r in archived] == [0.25]


def test_a_reviser_cannot_change_the_plans_settings(tmp_path):
    repo = make_repo(tmp_path)
    settings = repo / PLAN_DIR / "build.json"
    before = settings.read_bytes()
    raised = json.dumps({**BUILD, "plan_limits": {"phase_new_code_files": 4}})
    prepare = {"files": {PLAN_DIR + "/build.json": raised},
               "structured": revise_report("revised", PLAN_DIR + "/build.json")}
    drive(repo, [prepare, *HAPPY[2:]])
    assert halt(repo)[0] == "build-error"
    assert settings.read_bytes() == before


def test_a_check_the_gate_cannot_start_halts_before_its_build_is_paid(tmp_path):
    repo = make_repo(tmp_path, {**STAGES, "01.1": stage("make one", "first", "src/one.txt", "no-such-runner -q")})
    drive(repo, [BRIEF_REVIEW, REVISED_NOTHING])
    assert halt(repo)[0] == "build-error"
    assert not read(repo, "01.1.json")["record"].get("attempts")


def test_attempt_adding_a_test_fails(tmp_path):
    repo = make_repo(tmp_path)
    finding = {**CONFORMANCE, "fix_paths": ["src/one.txt", "tests/test_one.py"]}
    adds = {"files": {"src/one.txt": "one, fixed\n", "tests/test_one.py": "def test_a():\n    pass\n"},
            "structured": build_report("src/one.txt", "tests/test_one.py")}
    drive(repo, [*HAPPY[:6], review_step(findings=[finding]), adds])
    assert [(x["result"], x["why"]) for x in fix_attempts(repo)][:1] == [
        ("failed", "adds 1 test cases, fixer may add 0: tests/test_one.py::test_a (1)")], fix_attempts(repo)
    rows = "import pytest\n\n\n@pytest.mark.parametrize('n', range(4))\ndef test_a(n):\n    pass\n"
    refused_build_is_undone(tmp_path / "rows", {"tests/test_one.py": rows},
                            "adds 4 test cases, builder may add 0: tests/test_one.py::test_a (4)")
    refused_build_is_undone(tmp_path / "outside", {"tests/test_one.py": rows, "src/extra.txt": "extra\n"},
                            "changed files outside the stage: src/extra.txt")
    refused_build_is_undone(tmp_path / "uncollected", {"tests/test_one.py": "import no_such_module\n"},
                            "test cases not counted: ")


def test_a_phase_runs_to_its_end_on_codex_when_claude_cannot_take_calls(tmp_path, only_codex):
    repo = make_repo(tmp_path)
    result = drive(repo, HAPPY, table=only_codex(repo, repo / PLAN_DIR, TABLE))
    assert result.returncode == 0, result.stdout + result.stderr
    records = [read(repo, f"{sid}.json")["record"]["attempts"] for sid in STAGES]
    assert [x["tool"] for attempts in records for x in attempts] == ["codex", "codex"]
    assert {x["tool"] for x in read(repo, "phase.json")["record"]["runs"]} == {"codex"}
    assert not (tmp_path / "claude.log").exists()


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
@pytest.mark.parametrize("ends, exit, attempts", [
    ([refused_for_usage()], 1, [("codex", "accepted")]),
    ([{"exit": 7}, {"exit": 7}], 7, [("claude-code", "error"), ("codex", "accepted")]),
], ids=["out-of-quota", "stalled-twice"])
def test_a_build_its_tool_cannot_finish_moves_to_codex(tmp_path, claude_first, ends, exit, attempts):
    repo = make_repo(tmp_path)
    table = claude_first(repo, repo / PLAN_DIR, TABLE)
    result = drive(repo, [*HAPPY[:2], *ends, *HAPPY[2:]], table=table)
    assert result.returncode == 0, result.stdout + result.stderr
    assert [(x["tool"], x["result"]) for x in read(repo, "01.1.json")["record"]["attempts"]] == attempts
    runs = read(repo, "phase.json")["record"]["runs"]
    assert [(x["tool"], x["exit"]) for x in runs if x["result"] == "moved"] == [("claude-code", exit)]


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_phase_run_keeps_the_users_uncommitted_work(tmp_path, claude_first):
    (tmp_path / "repo" / "src").mkdir(parents=True)
    (tmp_path / "repo" / "src/user.txt").write_text("base\n")
    repo = make_repo(tmp_path)
    table = claude_first(repo, repo / PLAN_DIR, TABLE)
    (repo / "src/user.txt").write_text("staged\n")
    git(repo, "add", "src/user.txt")
    (repo / "src/user.txt").write_text("user\n")
    (repo / "notes.txt").write_text("mine\n")
    agent = refused_for_usage(files={"src/user.txt": "agent\n", "notes.txt": "agent\n", "added.txt": "agent\n"},
                              run=["git add src/user.txt"])
    seen = shlex.quote(str(tmp_path))
    retry = {**HAPPY[2], "run": [(f"cp src/user.txt {seen}/entry-user; cp notes.txt {seen}/entry-notes; "
                                  f"git show :src/user.txt > {seen}/entry-index; "
                                  f"ls added.txt > {seen}/entry-added 2>/dev/null || true")]}
    result = drive(repo, [*HAPPY[:2], agent, retry, *HAPPY[3:]], table=table)
    assert [(tmp_path / f"entry-{x}").read_bytes() for x in ("user", "notes", "index", "added")] == [
        b"user\n", b"mine\n", b"staged\n", b""]
    assert (repo / "src/user.txt").read_bytes() == b"user\n" and (repo / "notes.txt").read_bytes() == b"mine\n"
    assert git(repo, "show", ":src/user.txt") == "staged\n" and not (repo / "added.txt").exists()
    built(result)


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_phase_build_waits_once_when_both_tools_refuse(tmp_path, monkeypatch, claude_first):
    repo = make_repo(tmp_path)
    table = claude_first(repo, repo / PLAN_DIR, TABLE)
    slept = []
    monkeypatch.setattr(Clock, "now", lambda self: time.time() + sum(slept))
    monkeypatch.setattr(Clock, "sleep", lambda self, seconds: slept.append(seconds))
    claude_refused = refused_for_usage()
    window = claude_refused["events"][0]["rate_limit_info"]["unifiedWindows"]["five_hour"]
    window["resetsAt"] = time.time() + 300
    codex_refused = {"exit": 1, "run": ["echo 'You hit your usage limit'"]}
    built(drive(repo, [*HAPPY[:2], claude_refused, codex_refused, *HAPPY[2:]], table=table))
    # until Claude's own reset; Codex's refusal names none, so it is held for 900 seconds
    assert len(slept) == 1 and slept[0] < 600
    moved = [x["tool"] for x in read(repo, "phase.json")["record"]["runs"] if x["result"] == "moved"]
    assert moved == ["claude-code", "codex"]
    assert [x["tool"] for x in read(repo, "01.1.json")["record"]["attempts"]] == ["claude-code"]


def test_a_finished_phase_with_a_revised_stage_is_rebuilt_across_a_halt(tmp_path):
    broken = tmp_path / "broken"  # while it exists, the suite fails
    repo = make_repo(tmp_path, more={"build.json": {**BUILD, "suite": f"test ! -e {shlex.quote(str(broken))}"}})
    built(drive(repo, HAPPY))
    first = git(repo, "rev-parse", "HEAD").strip()
    one = read(repo, "01.1.json")
    one["brief"]["revision"] += 1
    (repo / PHASE / "01.1.json").write_text(json.dumps(one))
    broken.write_text("")
    again = {"files": {"src/one.txt": "one, again\n"}, "structured": build_report("src/one.txt")}
    halted = drive(repo, [again, STAGE_REVIEW, REVIEW])
    assert halted.returncode == 10, halted.stdout + halted.stderr
    assert halt(repo)[0] == "suite-failed"
    assert "built" not in read(repo, "phase.json")["record"]
    broken.unlink()
    built(drive(repo, [REVIEW]))
    fixes = git(repo, "log", "--format=%h %(trailers:key=Fixes-Stage,valueonly,separator=)", "--abbrev=7",
                f"{first}..HEAD").splitlines()
    fixed = [x.split() for x in fixes if len(x.split()) == 2]  # the commits with a Fixes-Stage trailer
    assert [sid for _, sid in fixed] == ["01.1"]
    assert "Fix-Reason: brief revised to revision 2" in git(repo, "log", "--format=%b", f"{first}..HEAD")
    assert "01.1 fix: Write one" in git(repo, "log", "--format=%s", f"{first}..HEAD").splitlines()
    assert read(repo, "phase.json")["record"]["built"] == fixed[0][0]
    assert (repo / PHASE / "review-1.json").is_file()


def test_a_finished_phase_with_every_stage_done_is_only_reported(tmp_path):
    repo = make_repo(tmp_path)
    built(drive(repo, HAPPY))
    record = (repo / PHASE / "phase.json").read_bytes()
    before = git(repo, "rev-parse", "HEAD"), git(repo, "status", "--porcelain")
    result = drive(repo, [])
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(repo) == 0
    assert git(repo, "rev-parse", "HEAD") == before[0]
    assert git(repo, "status", "--porcelain") == before[1]
    assert (repo / PHASE / "phase.json").read_bytes() == record


CALC = "# adds one\ndef up(x):\n    return x + 1\n"
TOOL = "# runs it\necho one\n"
GUIDE = "Check every assumption.\n"


def curated(tmp_path, edits, *more):
    (tmp_path / "repo" / "src").mkdir(parents=True)
    (tmp_path / "repo" / "src/calc.py").write_text(CALC)
    (tmp_path / "repo" / "src/tool.sh").write_text(TOOL)
    (tmp_path / "repo" / "src/guide.md").write_text(GUIDE)
    repo = make_repo(tmp_path, stages={})
    base = git(repo, "rev-parse", "HEAD").strip()
    report = {"result": "done", "reason": None, "files": [{"path": p, "change": "text"} for p in edits],
              "approvals": [], "suggestions": [], "process": None}
    result = drive(repo, [{"files": edits, "structured": report}, *more])
    commits = [git(repo, "show", "--format=", "--name-only", c).split()
               for c in git(repo, "rev-list", f"{base}..HEAD").split()]
    outside = [[p for p in c if not p.startswith(PLAN_DIR)] for c in commits]
    return repo, result, [c for c in outside if c]


def test_a_docs_phase_without_stages_commits_the_curators_checked_edits_once(tmp_path):
    reader = {"result": "text-only", "reason": None, "process": None,
              "checked": [{"path": "src/tool.sh", "verdict": "text-only", "why": "a comment"}]}
    edits = {"src/calc.py": CALC.replace("adds one", "the next number"),
             "src/tool.sh": TOOL.replace("runs it", "prints one")}
    repo, result, commits = curated(tmp_path, edits, {"structured": reader})
    built(result)
    assert commits == [["src/calc.py", "src/tool.sh"]]
    done = read(repo, "phase.json")["record"]["curator"]
    assert done["by_reader"] == ["src/tool.sh"]
    assert done["by_script"] == ["src/calc.py"]


def test_a_curator_edit_that_changes_code_is_undone_and_halts_the_phase(tmp_path):
    edits = {"src/calc.py": CALC.replace("adds one", "the next number").replace("x + 1", "x - 1")}
    repo, result, commits = curated(tmp_path, edits)
    assert result.returncode == 10, result.stdout + result.stderr
    assert halt(repo) == ("curate-failed", None)
    assert (repo / "src/calc.py").read_text() == CALC
    assert commits == []


def test_a_curator_edit_that_drops_an_instruction_of_a_guide_is_undone_and_halts_the_phase(tmp_path):
    reader = {"result": "code-changed", "reason": None, "process": None,
              "checked": [{"path": "src/guide.md", "verdict": "code-changed", "why": "checks fewer assumptions"}]}
    repo, result, commits = curated(tmp_path, {"src/guide.md": "Check the open assumptions.\n"}, {"structured": reader})
    assert result.returncode == 10, result.stdout + result.stderr
    assert halt(repo) == ("curate-failed", None)
    assert (repo / "src/guide.md").read_text() == GUIDE
    assert commits == []


def stage_calls(work, sid):
    return [label for label in call_labels(work) if label.endswith(f"-{sid}")]


def test_a_stage_review_finding_is_repaired_before_the_stage_commit(tmp_path):
    repo = make_repo(tmp_path)
    finding = {**CONFORMANCE, "action": "fix", "fix_paths": ["src/one.txt"], "size": None, "kind": None,
               "level": None, "removes": []}
    found = {"structured": {**STAGE_REVIEW["structured"], "verdict": "not-ready", "findings": [finding]}}
    unchecked = {"structured": {**STAGE_REVIEW["structured"],
                                "items": [{"id": "d1", "verdict": "not-checked", "evidence": "no budget left"}]}}
    answer = {"id": "01.1:r1:0", "verdict": "fixed", "reason": "rewrote the line", "paths": []}
    repair = {"files": {"src/one.txt": "one, fixed\n"},
              "structured": {**build_report("src/one.txt"), "finding_answers": [answer]}}
    gap = {"structured": {**found["structured"], "findings": [{**finding, "action": "plan-gap"}]}}
    raise_revision = ("import json, sys; d = json.load(open(sys.argv[1])); "
                      "d['brief'].update(revision=2, goal='two, revised'); json.dump(d, open(sys.argv[1], 'w'))")
    revise = {"run": [f'{sys.executable} -c "{raise_revision}" {PHASE}/01.2.json'],
              "structured": {**revise_report("revised", f"{PHASE}/01.2.json"), "decision_confirmed": None}}
    result = drive(repo, [BRIEF_REVIEW, REVISED_NOTHING, BUILD_ONE, unchecked, found, repair, BUILD_TWO, gap, revise,
                          {**BUILD_TWO, "files": {"src/two.txt": "two, rebuilt\n"}}, STAGE_REVIEW, REVIEW])
    assert stage_calls(repo.parent / "work", "01.1") == [
        "build-01.1", "stage-review-01.1", "stage-review-01.1", "stage-repair-01.1"]
    commit = read(repo, "01.1.json")["record"]["attempts"][-1]["commit"]
    assert git(repo, "show", f"{commit}:src/one.txt") == "one, fixed\n"
    assert git(repo, "show", "HEAD:src/two.txt") == "two, rebuilt\n"
    work = repo.parent / "work"
    told = [re.findall(r"`(\S+/failed\.patch)`", sent)
            for sent in (call_inputs(work, "revise")[-1], call_inputs(work, "build-01.2")[-1])]
    assert told[0] == told[1] and "+two\n" in Path(told[0][0]).read_text()
    built(result)


def values(line):
    return re.findall(r"\bs1\b|src/[\w.]+\w(?::\d+)?|\bpaid_sum\b|\btotal\b|\b\d+\.\d+\b", line)


def before_patch(text):
    return text.split("\ndiff --git ")[0].splitlines()


def test_a_review_that_skips_a_renamed_look_alike_is_asked_again(tmp_path):
    body = "(rows):\n    return sum(int(r.amount) for r in rows if r.kind == 'paid')\n"
    (tmp_path / "repo/src").mkdir(parents=True)
    (tmp_path / "repo/src/calc.py").write_text("def total" + body)
    one = STAGES["01.1"]
    files = [{"path": p, "action": "create", "role": "the file", "lines": "under 30"}
             for p in ("src/new.py", "src/tool.js")]
    repo = make_repo(tmp_path, {"01.1": {**one, "brief": {**one["brief"], "files": files,
                                                         "checks": ["test -f src/new.py"]}}})
    output = tmp_path / "checks.txt"
    check = f"{sys.executable} {PLUGIN}/scripts/build-check.py checks {PHASE} 01.1 --repo . 2> {output}; true"
    build = {"files": {"src/new.py": "def paid_sum" + body, "src/tool.js": "export const one = 1;\n"},
             "run": [check], "structured": build_report("src/new.py", "src/tool.js")}
    answered = {"structured": {**STAGE_REVIEW["structured"],
                               "similar": [{"id": "s1", "verdict": "different", "reason": "read"}]}}
    new = [{"file": f["path"], "verdict": "needed", "requirement": "r", "closest_file": "src/calc.py", "finding": None}
           for f in files]
    reviewed = {"structured": {**REVIEW["structured"], "new_files": new}}
    result = drive(repo, [BRIEF_REVIEW, REVISED_NOTHING, build, STAGE_REVIEW, answered, reviewed])
    told = [values(line.split("] ", 1)[1]) for line in output.read_text().splitlines() if line.startswith("[similar-")]
    assert told == [["src/new.py:1", "paid_sum", "src/calc.py:1", "total", "1.0"], ["src/tool.js"]]
    first, *again = call_inputs(repo.parent / "work", "stage-review-01.1")
    assert [values(line) for line in first.splitlines() if re.search(r"\bs1\b", line)] == [
        ["s1", "paid_sum", "src/new.py:1", "total", "src/calc.py:1", "1.0"]]
    head = before_patch(first)
    assert {p for line in head if not re.search(r"\bs1\b", line)
            for p in ("src/new.py", "src/tool.js") if p in line} == {"src/tool.js"}
    added = [[line for line in sent.splitlines() if line not in first.splitlines()] for sent in again]
    assert [{i for line in lines for i in ("s1", "d1") if re.search(rf"\b{i}\b", line)} for lines in added] == [{"s1"}]
    built(result)


def test_a_phase_finding_is_fixed_by_the_stage_that_lists_its_file(tmp_path):
    repo = make_repo(tmp_path)
    finding = {**CONFORMANCE, "stage": "phase", "fix_paths": ["src/one.txt"]}
    fix = {"files": {"src/one.txt": "one, fixed\n"}, "structured": build_report("src/one.txt")}
    result = drive(repo, [*HAPPY[:6], review_step(findings=[finding]), fix])
    assert [f["stage"] for f in read(repo, "review.json")["findings"]] == ["01.1"]
    assert [x for x in call_labels(repo.parent / "work") if x.startswith(("fix-", "revise"))] == ["fix-01.1"]
    assert [x["status"] for x in read(repo, "phase.json")["record"]["findings"]] == ["fixed"]
    assert "Fix-Reason: review finding: fix " in git(repo, "log", "--format=%b")
    built(result)


def test_a_capped_stage_review_is_resumed_once_and_a_second_cap_halts(tmp_path):
    repo = make_repo(tmp_path)
    capped = {"exit": 8, "cost": 0.8}
    result = drive(repo, [BRIEF_REVIEW, REVISED_NOTHING, BUILD_ONE, capped, STAGE_REVIEW, BUILD_TWO, capped, capped])
    logged = [json.loads(x) for x in (repo.parent / "steps.json.calls").read_text().splitlines()]
    first, top_up = logged[3:5]
    assert [top_up[top_up.index(flag) + 1] for flag in ("--resume", "--max-budget-usd")] == [
        first[first.index("--session-id") + 1], "1.1"]
    assert result.returncode == 10, result.stdout + result.stderr
    assert halt(repo) == ("review-capped", "01.2")
    assert git(repo, "ls-tree", "-r", "--name-only", "HEAD", "src").split() == ["src/base.txt", "src/one.txt"]


def test_a_review_fix_is_committed_only_once_the_suite_passes_on_its_edits(tmp_path):
    repo = make_repo(tmp_path, more={"build.json": {**BUILD, "suite": "! grep -q bad src/one.txt"}})
    fixes = [{"files": {"src/one.txt": text}, "structured": build_report("src/one.txt")} for text in ("bad\n", "good\n")]
    drive(repo, [*HAPPY[:6], review_step(findings=[CONFORMANCE]), *fixes])
    assert git(repo, "show", "HEAD:src/one.txt") == "good\n"
    assert [x["result"] for x in read(repo, "01.1.json")["record"]["attempts"]] == ["accepted", "rejected", "accepted"]


def test_a_suite_over_its_limit_on_the_writers_tests_leaves_them_uncommitted_and_halts(tmp_path, monkeypatch):
    monkeypatch.setattr(run_context, "SUITE_LIMIT", 2)
    outcomes = [{**x, "phase": "01"} for x in PLAN["outcomes"]]
    suite = "test ! -e tests/test_new.py || sleep 600"
    repo = make_repo(tmp_path, plan={**PLAN, "outcomes": outcomes}, more={"build.json": {**BUILD, "suite": suite}})
    part = {"asserts": ["assert 1 + 1 == 2"], "decides": "src/one.txt:1", "line": "one", "reader": "user",
            "change": "one to two", "failed": "assert 1 + 1 == 2"}
    report = {"tests": [{"test": "tests/test_new.py::test_new", "outcomes": ["O1"], "entry": "e", "parts": [part]}],
              "covered": [], "skipped": [], "failing": [], "conventions": [], "process": None}
    writer = {"files": {"tests/test_new.py": "def test_new():\n    assert 1 + 1 == 2\n"}, "structured": report}
    halted = drive(repo, [*HAPPY[:6], writer])
    assert halt(repo)[0] == "suite-slow", halted.stdout + halted.stderr
    assert git(repo, "status", "--porcelain", "--untracked-files=all", "tests") == "?? tests/test_new.py\n"


# nothing unresolved, so only a brief-review finding can ask for a prepare revise
SETTLED = {"01-demo/phase.json": {**PHASE_JSON, "brief": {**PHASE_JSON["brief"], "assumptions": []}}}
CLASH = {"type": "contradiction", "stages": ["01.1", "01.2"], "evidence": "one writes what two forbids",
         "recommendation": "let two allow it"}
CLASHES = {"structured": {"brief_findings": [CLASH], "open_item_answers": []}}
CLASH_PROBLEM = ["- Problem: brief-review: phase 01",
                 "  - contradiction 01.1, 01.2: one writes what two forbids Recommendation: let two allow it"]


def problem_lines(inputs):
    lines = inputs.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("- Problem:"))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("- ")), len(lines))
    return [line for line in lines[start:end] if line]


def test_one_review_reads_every_stage_of_the_phase_once_all_are_briefed(tmp_path):
    repo = make_repo(tmp_path, more=SETTLED)
    drive(repo, [CLASHES, REVISED_NOTHING, BUILD_ONE])
    work = tmp_path / "work"
    named, = [x for x in call_inputs(work, "brief-review-01")[0].splitlines() if x.startswith("- Stage files:")]
    assert named.split("`")[1::2] == [str(repo / PHASE / "01.1.json"), str(repo / PHASE / "01.2.json")]


def test_a_rerun_sends_the_recorded_findings_to_the_revise_without_a_second_review(tmp_path):
    repo = make_repo(tmp_path, more=SETTLED)
    drive(repo, [CLASHES, {"exit": 1}])
    drive(repo, [REVISED_NOTHING, *HAPPY[2:]])
    work = tmp_path / "work"
    assert call_labels(work)[:4] == ["brief-review-01", "prepare", "prepare", "build-01.1"]
    assert problem_lines(call_inputs(work, "prepare")[1]) == CLASH_PROBLEM


def open_items(assumed, notes):
    brief = {**PHASE_JSON["brief"], "notes": notes,
             "assumptions": [{"status": "open", "text": t, "evidence": "e"} for t in assumed]}
    return {"01-demo/phase.json": {**PHASE_JSON, "brief": brief}}


def answers(*rows):
    found = [{"id": i, "verdict": v, "reason": "read"} for i, v in rows]
    return {"structured": {"brief_findings": [], "open_item_answers": found}}


def test_settled_and_deferred_items_build_without_prepare(tmp_path):
    repo = make_repo(tmp_path, more=open_items(["one", "two"], ["at build: three", "at build: four"]))
    reviewed = answers(("A1", "settled"), ("A2", "later"), ("N1", "settled"), ("N2", "later"))
    drive(repo, [reviewed, *HAPPY[2:]])
    brief = read(repo, "phase.json")["brief"]
    assert call_labels(repo.parent / "work")[:2] == ["brief-review-01", "build-01.1"]
    assert {a["text"]: a["status"] for a in brief["assumptions"]} == {"one": "verified", "two": "open"}
    assert brief["notes"] == ["settled: three (brief review: read)", "at build: four"]


def test_a_changed_or_twice_answered_item_goes_to_prepare(tmp_path):
    repo = make_repo(tmp_path, more=open_items(["one"], ["at build: two"]))
    reviewed = answers(("A1", "change"), ("N1", "settled"), ("N1", "settled"))
    drive(repo, [reviewed, REVISED_NOTHING, *HAPPY[2:]])
    work = repo.parent / "work"
    assert call_labels(work)[:3] == ["brief-review-01", "prepare", "build-01.1"]
    told, = call_inputs(work, "prepare")
    problem = re.search(r"^- Problem: .*\n((?:  - .*\n?)*)", told, re.MULTILINE)[1]
    assert read(repo, "phase.json")["brief"]["notes"] == ["at build: two"]
    assert sorted(problem.splitlines()) == ["  - A1 one: change: read", "  - N1 at build: two: unanswered"]


LIGHT_FORM = {"change": "Add src/one.txt.\nIt holds one line.", "done_when": ["it holds one"],
              "files": [{"path": "src/one.txt", "action": "create", "role": "holds one", "lines": "under 30"}]}
NO_TEST_WRITTEN = {"structured": {"tests": [], "covered": [], "skipped": [{"outcome": "O1", "why": "loud"}],
                                  "failing": [], "conventions": [], "process": None}}


def light_repo(tmp_path, form):
    r = tmp_path / "repo"
    plan = r / PLAN_DIR
    plan.mkdir(parents=True)
    (r / "base.txt").write_text("base\n")
    (plan / "build.json").write_text(json.dumps({**BUILD, "suite": "true"}))
    (plan / "models-available.json").write_text(json.dumps(AVAILABLE))
    (tmp_path / "form.json").write_text(json.dumps(form))
    git(r, "init", "-q")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "base")
    with contextlib.redirect_stdout(io.StringIO()):
        assert select_models.main([str(plan / "models-available.json"), "--table", str(TABLE),
                                   "--out", str(plan / "models.md")]) == 0
        assert plan_mode.main(["light", str(tmp_path / "form.json"), str(plan), "--repo", str(r)]) == 0
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "plan")
    return r


@pytest.mark.parametrize("approved,limit,writer,labels", [
    ({}, 0, [], ["build-01.1", "review"]),
    ({"test": "one is written"}, 1, [NO_TEST_WRITTEN], ["build-01.1", "test-writer", "review"]),
])
def test_a_light_plan_is_built_with_the_test_allowance_of_its_form(tmp_path, approved, limit, writer, labels):
    repo = light_repo(tmp_path, {**LIGHT_FORM, **approved})
    built(drive(repo, [BUILD_ONE, *writer, REVIEW], phase=PLAN_DIR + "/01-light"))
    assert call_labels(tmp_path / "work") == labels
    assert json.loads((repo / PLAN_DIR / "build.json").read_text())["test_limit"] == limit
    sent = [x for text in call_inputs(tmp_path / "work", "test-writer") for x in text.splitlines()]
    assert [x for x in sent if x.startswith("- Test limit:")] == ["- Test limit: 1"] * limit
    observed = [x.split(": ", 1)[1].split(" Check: ")[0] for x in sent if x.startswith("  - O1 ")]
    assert observed == ["one is written"][:limit]
    assert subjects(repo)[1] == "01.1 Add src/one.txt."


def test_a_build_is_refused_while_another_holds_the_working_tree(tmp_path):
    repo = make_repo(tmp_path)
    before = (repo / PHASE / "phase.json").read_text()
    with try_lock(str(repo / ".git" / "phased-delivery.lock")):
        result = drive(repo, HAPPY)
    assert result.returncode == 2, result.stdout + result.stderr
    assert f"another build is running on the working tree {repo.resolve()}" in result.stderr
    assert calls(repo) == 0
    assert (repo / PHASE / "phase.json").read_text() == before
