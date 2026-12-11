"""Run-throughs of pd.cli.run_phase with the fake claude, ported from tests/test_run_phase.py: each scenario
drives whole phases over a temporary git repository and checks what run-phase.py does. The driver runs in this
process, but where a scenario's repository tracks the plugin, which makes the driver re-execute itself."""
import contextlib
import importlib.util
import io
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from unittest import mock

import pytest

from pd.cli import plan_check, run_phase, select_models
from pd.data.files import validate
from pd.data.plan import call_schema
from pd.effects import models, system
from pd.rules.review import entry_key
from pd.services.review_fix import NAMES
from test_gate import strict_problems

PLUGIN = Path(__file__).resolve().parents[2]
FAKE_CLAUDE = PLUGIN / "tests" / "fake-claude.sh"
TABLE = PLUGIN / "tests" / "fixtures" / "models.json"
PLAN_DIR = "docs/plan"
PHASE = PLAN_DIR + "/01-demo"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

# One pair only, so a stage's ladder is used up by its first failed build.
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


def stage(title, order, path, tests=(), check=None):
    return {"brief": {"revision": 1, "title": title, "kind": "docs", "order": order,
                      "files": [{"path": path, "action": "create", "role": "the file", "lines": "under 30"}],
                      "provides": [], "uses": [], "goal": title,
                      "context": {"builds_on": [], "code_read": [], "design": []},
                      "behaviour": [], "external_inputs": [], "tests": list(tests), "done_when": ["it exists"],
                      "checks": [check or f"test -f {path}"], "out_of_scope": [],
                      "model_basis": dict.fromkeys("JRCKPVS", 0)},
            "record": {}}


STAGES = {
    "01.1": stage("Write one", "first", "src/one.txt",
                  [{"test": "src/one.txt", "kind": "outcome", "action": "writes", "proves": "one exists",
                    "outcome": "O1"}],
                  "cat src/one.txt && echo warn >&2"),
    "01.2": stage("Write two", "after 01.1", "src/two.txt"),
}

VERIFIED = {"ran": ["the stage's check"], "read": [], "unverified": []}


def build_report(*paths, result="done", reason=None):
    """A build's or fix's structured report changing paths."""
    return {"result": result, "reason": reason, "files": [{"path": p, "change": "wrote it"} for p in paths],
            "done_when": [{"item": "it exists", "met": True, "how": "the check passed"}], "verified": VERIFIED,
            "deviations": [], "handoff": [], "process": None}


def revise_report(result, *paths):
    """A prepare's or reviser's structured report changing paths."""
    return {"result": result, "level": None, "reason": None, "files": [{"path": p, "change": "revised"} for p in paths],
            "verified": VERIFIED, "deviations": [], "handoff": [], "process": None}


def stopped_report(why, *paths):
    """A build's or fix's structured report stopped for why, needing paths."""
    return build_report(result="stopped", reason={"needs": "a ruling", "paths": list(paths), "why": why})


# fake claude steps
REVISED_NOTHING = {"structured": revise_report("unchanged")}
BUILD_ONE = {"files": {"src/one.txt": "one\n"}, "structured": build_report("src/one.txt")}
BUILD_TWO = {"files": {"src/two.txt": "two\n"}, "structured": build_report("src/two.txt")}


def review_report(verdict, *findings):
    """A conformance or structure pass's structured report, with every finding's optional fields given as null and
    its fix_paths and removes, when not given, as empty."""
    nulls = {"size": None, "kind": None, "level": None, "fix_paths": [], "removes": []}
    return {"structured": {"verdict": verdict, "findings": [{**nulls, **f} for f in findings], "handoff": [], "process": None}}


def review_step(findings=(), verdict="ready"):
    return review_report(verdict, *findings)


def practice(structure=()):
    """The structure pass's step, with those findings; the reuse pass calls no model."""
    return [review_report("ready", *structure)]


REVIEW, PRACTICE = review_step(), practice()
HAPPY = [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE]

# a call claude refused for usage: its rate-limit event is rejected (the reset already passed, so no wait)
REFUSED = {"events": [{"type": "rate_limit_event", "written_at": "2026-12-02T23:26:37Z", "rate_limit_info": {
    "status": "rejected", "unifiedWindows": {"five_hour": {"utilization": 1, "resetsAt": 1796255400},
                                             "seven_day": {"utilization": 0.81, "resetsAt": 1796299200}}}}],
           "report": "", "exit": 1}


def practice_finding(kind_type, kind, level, **more):
    return {"type": kind_type, "severity": "should-fix", "stage": "01.1", "file": "src/one.txt", "line": 1,
            "evidence": "e", "action": "note", "kind": kind, "level": level, "fix_paths": [], "removes": [], **more}


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV},
                          capture_output=True, text=True, check=True).stdout


def make_repo(tmp_path, stages=STAGES, plan=PLAN, more=None):
    """A git repository with one commit holding plan with phase 01 of stages and the plan folder's more files; files
    already in it are kept."""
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


def fake_env(repo, steps, stall=None):
    """The environment of a driver run whose claude is the fake taking steps in order; each claude command line is
    logged to claude.log beside the repository."""
    tmp = repo.parent
    (tmp / "bin").mkdir(exist_ok=True)
    stub = tmp / "bin" / "claude"
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{tmp / "claude.log"}"\nexec sh "{FAKE_CLAUDE}" "$@"\n')
    stub.chmod(0o755)
    (tmp / "steps.json").write_text(json.dumps(steps))
    Path(f"{tmp / 'steps.json'}.calls").unlink(missing_ok=True)
    return {**GIT_ENV, "PATH": f"{tmp / 'bin'}:{os.environ['PATH']}", "FAKE_CLAUDE_PLAN": str(tmp / "steps.json"),
            **({"CLAUDE_BUILD_STALL": str(stall)} if stall else {})}


def drive(repo, steps, phase=PHASE, stall=None, table=TABLE, process=False):
    """pd.cli.run_phase on the phase with the fake claude, as a finished process: in this process, or with process as
    python3 -m, which a driver that re-executes itself needs. The fixture plan's records then pass their strict
    schemas."""
    env = {**fake_env(repo, steps, stall), "PYTHONPATH": str(PLUGIN)}
    args = [str(x) for x in (phase, "--repo", repo, "--table", table, "--work", repo.parent / "work")]
    if process:
        result = subprocess.run([sys.executable, "-m", "pd.cli.run_phase", *args], cwd=repo, env={**os.environ, **env},
                                check=False, capture_output=True, text=True)
    else:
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


def read(repo, name, phase=PHASE):
    return json.loads((repo / phase / name).read_text())


def halt(repo):
    found = read(repo, "phase.json")["record"].get("halt") or {}
    return found.get("reason"), found.get("stage")


def subjects(repo):
    return git(repo, "log", "--format=%s").splitlines()


def call_folders(work):
    """The call folders in work, in call order."""
    return [p for p in sorted(work.iterdir(), key=lambda p: (len(p.name), p.name)) if p.is_dir()]


def call_inputs(work, label):
    """The inputs.md of each call folder in work with that label, in call order."""
    return [(p / "inputs.md").read_text() for p in call_folders(work) if p.name.split("-", 1)[1] == label]


def built(result):
    assert result.returncode == 0, result.stdout + result.stderr


def in_order(result, wanted):
    lines = result.stderr.splitlines()
    assert all(x in lines for x in wanted), result.stderr
    assert [lines.index(x) for x in wanted] == sorted(lines.index(x) for x in wanted), result.stderr


def happy_path(tmp_path):
    repo = make_repo(tmp_path)
    result = drive(repo, HAPPY)
    built(result)
    assert calls(repo) == 5
    assert "Status: built" in (repo / PHASE / "phase.md").read_text()
    assert [s[:4] for s in subjects(repo)[1:3]] == ["01.2", "01.1"]
    assert git(repo, "status", "--porcelain") == ""
    assert all(x in result.stdout for x in ("Codex: off (driver version 1)", "Prepare: run", "Halt: none"))
    assert result.stderr.splitlines()[0] == f"[driver-script] work: {tmp_path / 'work'}"
    assert (tmp_path / "work" / "feed.log").read_text() == result.stderr
    in_order(result, ["[driver-script] phase 01-demo: start", "[driver-script] prepare: an open assumption",
                      "[driver-script] stage 01.1: build", "[build-01.1-gpt-9-sol-h] thinking: fake thinking", "[build-01.1-gpt-9-sol-h] Bash: true",
                      "[driver-script] stage 01.1: checks", "[check-01.1-script] $ cat src/one.txt && echo warn >&2",
                      "[check-01.1-script] one", "[check-01.1-script] warn", "[check-01.1-script] exit 0", "[driver-script] stage 01.1: accepted",
                      "[driver-script] review: start", "[driver-script] review round 1: 0 findings", "[driver-script] finish: built"])


def halt_and_resume(tmp_path):
    repo = make_repo(tmp_path)
    # claude exits 3 after writing the file: an error that is not the model's
    first = drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "exit": 3}])
    assert first.returncode == 10, first.stdout + first.stderr
    assert halt(repo) == ("build-error", "01.1") and not (repo / "src/one.txt").exists()
    assert "Halt: build-error at build 01.1" in first.stdout
    (repo / "src/base.txt").write_text("edited\n")  # the user's edit between runs is kept
    second = drive(repo, [BUILD_ONE, {**BUILD_TWO, "exit": 3}])
    assert second.returncode == 10 and calls(repo) == 2, second.stdout + second.stderr
    assert halt(repo) == ("build-error", "01.2") and read(repo, "01.1.json")["record"]["commit"]
    assert (repo / "src/base.txt").read_text() == "edited\n"
    built(drive(repo, [BUILD_TWO, REVIEW, *PRACTICE]))
    assert [h["cleared"] is not None for h in read(repo, "phase.json")["record"]["halts"]] == [True, True]


def stall(tmp_path):
    repo = make_repo(tmp_path)
    built(drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "sleep": 2}, *HAPPY[1:]], stall=0.5))
    assert calls(repo) == 6
    stalled, accepted = read(repo, "01.1.json")["record"]["attempts"]
    assert (stalled["result"], stalled["exit"], stalled["cost"], stalled["cap"]) == ("error", 7, None, accepted["cap"])
    folder = next((tmp_path / "work").glob("*-build-01.1.stalled-1"))
    assert (folder / "stall.md").read_text().startswith("Stopped: ")
    assert (folder.parent / folder.name.removesuffix(".stalled-1") / "report.md").exists()


def refused_call(tmp_path):
    repo = make_repo(tmp_path)
    built(drive(repo, [REVISED_NOTHING, REFUSED, *HAPPY[1:]]))
    assert [x["result"] for x in read(repo, "01.1.json")["record"]["attempts"]] == ["accepted"]
    folder = next((tmp_path / "work").glob("*-build-01.1.rejected-1"))
    assert (folder.parent / folder.name.removesuffix(".rejected-1") / "report.md").exists()


def fix_and_move(tmp_path):
    # 01.1's fixer needs src/two.txt, which 01.2 owns: no step up; 01.2's fix makes the change
    repo = make_repo(tmp_path)
    finding = {"type": "bug", "severity": "should-fix", "stage": "01.1", "file": "src/one.txt", "line": 1,
               "evidence": "e", "action": "fix"}
    outside = {"structured": stopped_report("the fix belongs in two.txt", "src/two.txt")}
    fixed = {"files": {"src/two.txt": "two, fixed\n"}, "structured": build_report("src/two.txt")}
    result = drive(repo, [*HAPPY[:3], review_step(findings=[finding]), *PRACTICE, outside, fixed])
    built(result)
    assert "[driver-script] fix 01.1: the fix needs src/two.txt, which 01.2 owns: fixing there" in result.stderr
    assert "one step up" not in result.stderr
    assert "src/two.txt" in git(repo, "log", "--grep=Fixes-Stage: 01.2", "--name-only", "--format=")


def review_rounds(tmp_path):
    repo = make_repo(tmp_path)
    local = practice_finding("structure", "pattern", "low", action="fix", size="local")
    fixed = {"files": {"src/one.txt": "one, fixed\n"}, "structured": build_report("src/one.txt")}
    result = drive(repo, [*HAPPY[:4], *practice(structure=[local]), fixed])
    built(result)
    assert calls(repo) == 6  # round 2 calls no model, and there is no round 3
    assert not call_inputs(tmp_path / "work", "review-structure-r2")
    assert read(repo, "review-structure-r2.json") == {"findings": [], "verdict": "ready"}
    assert read(repo, "phase.json")["record"]["findings"] == [
        {"index": 0, "status": "fixed", "pass": "structure", "round": 1}]


def review_restart(tmp_path):
    repo = make_repo(tmp_path)
    high = practice_finding("structure", "limit", "high", severity="blocking", action="fix")
    raised = practice(structure=[high])[0]
    failed_fix = {"structured": stopped_report("cannot")}
    raise_one = {"brief": {PHASE + "/01.1.json": {"revision": 2}}, "structured": revise_report("revised", PHASE + "/01.1.json")}
    # each fixer stops at once: no step up; the reviser reopens 01.1 once
    steps = [*HAPPY[:4], *practice(structure=[high]), failed_fix, raise_one, BUILD_ONE, raised, failed_fix]
    result = drive(repo, steps)
    built(result)
    assert calls(repo) == len(steps) and "one step up" not in result.stderr
    [problem] = call_inputs(tmp_path / "work", "revise")
    assert ("- Problem: practice: stage 01.1\n  - the fixer of 01.1 stopped: cannot\n  - high limit src/one.txt:1: e\n"
            "Causes to check: ") in problem, problem
    assert all((repo / PHASE / n).exists() for n in ("review.json", "review-reuse.json", "review-structure-1.json"))
    record = read(repo, "phase.json")["record"]
    assert record["review_restarts"] == 1
    assert {"index": 0, "status": "noted", "pass": "structure", "round": 1} in record["findings"]


def suite_reuse(tmp_path):
    # 01.2's own check may not be the suite, which plan-check refuses
    repo = make_repo(tmp_path, {**STAGES, "01.2": stage("Write two", "after 01.1", "src/two.txt", check="cat src/two.txt")})
    (repo / PLAN_DIR / "build.json").write_text(json.dumps({**BUILD, "suite": "echo ran >> ../suite.log; true"}))
    git(repo, "commit", "-q", "-am", "suite")
    first = drive(repo, [*HAPPY[:3], {**REVIEW, "exit": 3}])
    assert first.returncode == 10, first.stdout + first.stderr
    # the passing run on the same commit is reused by the review after the halt
    second = drive(repo, [REVIEW, *PRACTICE])
    built(second)
    assert "[driver-script] suite: reused" in second.stderr
    assert (tmp_path / "suite.log").read_text() == "ran\n"
    assert [x["when"] for x in read(repo, "phase.json")["record"]["suite"]] == ["review"]


def plan_outside(tmp_path):
    # a plan folder outside --repo: stages are committed, the plan folder is left alone
    repo = make_repo(tmp_path)
    outside = tmp_path / "plan"
    (repo / PLAN_DIR).rename(outside)
    git(repo, "commit", "-q", "-am", "move the plan out")
    phase = outside / "01-demo"
    built(drive(repo, [*HAPPY[:3], REVIEW, *PRACTICE], phase=phase))
    assert "Status: built" in (phase / "phase.md").read_text()
    assert [s[:4] for s in subjects(repo)[:2]] == ["01.2", "01.1"]
    assert git(repo, "status", "--porcelain") == ""


def self_hosting(tmp_path):
    # the repository tracks a copy of this plugin whose run_phase command marks its start
    plugin = tmp_path / "repo" / "tools" / "phased-delivery"
    for part in ("pd", "scripts", "skills", ".claude-plugin"):
        shutil.copytree(PLUGIN / part, plugin / part, ignore=shutil.ignore_patterns("__pycache__"))
    command = plugin / "pd" / "cli" / "run_phase.py"
    command.write_text('import sys; print("[snapshot] loaded", file=sys.stderr)\n' + command.read_text())
    repo = make_repo(tmp_path)
    short = git(repo, "rev-parse", "--short", "HEAD").strip()
    result = drive(repo, HAPPY, process=True)
    built(result)
    lines = result.stderr.splitlines()
    assert lines.count("[snapshot] loaded") == 1 and lines.count(f"[driver-script] plugin: repo at {short}") == 1, result.stderr
    assert (repo / PLAN_DIR / "runs" / "01-demo" / f"plugin-{short}" / "pd" / "cli" / "run_phase.py").is_file()
    assert read(repo, "phase.json")["record"].get("built")
    assert not git(repo, "status", "--porcelain")


def snapshot_before_pd(tmp_path):
    # the repository tracks a copy of the plugin from before the cutover: its old driver resumes the phase
    plugin = tmp_path / "repo" / "tools" / "phased-delivery"
    shutil.copytree(PLUGIN / ".claude-plugin", plugin / ".claude-plugin")
    (plugin / "scripts").mkdir()
    (plugin / "scripts" / "run-phase.py").write_text('import sys; print("[old driver]", *sys.argv[1:])\n')
    repo = make_repo(tmp_path)
    result = drive(repo, [], process=True)
    built(result)
    assert result.stdout == f"[old driver] {PHASE} --repo {repo} --table {TABLE} --work {tmp_path / 'work'}\n"
    assert calls(repo) == 0


def blocked_by_earlier_stage(tmp_path):
    # 01.1's build breaks src/base.txt, which 01.2's check reads: 01.2's try is blocked, not failed
    one = stage("Write one", "first", "src/one.txt", STAGES["01.1"]["brief"]["tests"], STAGES["01.1"]["brief"]["checks"][0])
    one["brief"]["files"].append({"path": "src/base.txt", "action": "edit", "role": "the base", "lines": "under 30"})
    repo = make_repo(tmp_path, {"01.1": one, "01.2": stage("Write two", "after 01.1", "src/two.txt",
                                                           check="grep -qx base src/base.txt")})
    breaks = {"files": {"src/one.txt": "one\n", "src/base.txt": "broken\n"},
              "structured": build_report("src/one.txt", "src/base.txt")}
    reopen = {"brief": {PHASE + "/01.1.json": {"revision": 2}}, "structured": revise_report("revised", PHASE + "/01.1.json")}
    repaired = {"files": {"src/base.txt": "base\n"}, "structured": build_report("src/base.txt")}
    built(drive(repo, [REVISED_NOTHING, breaks, BUILD_TWO, reopen, repaired, BUILD_TWO, REVIEW, *PRACTICE]))
    blocked, accepted = read(repo, "01.2.json")["record"]["attempts"]
    assert (blocked["result"], blocked["blamed"]["stage"], accepted["result"]) == ("blocked", "01.1", "accepted")
    assert (blocked["model"], blocked["effort"]) == (accepted["model"], accepted["effort"])
    [problem] = call_inputs(tmp_path / "work", "revise")
    assert "check grep -qx base src/base.txt broken by stage 01.1" in problem, problem


# a structure finding with no kind breaks a practice finding rule
INVALID_REVIEW = review_step(findings=[{"type": "structure", "severity": "should-fix", "stage": "01.1",
                                        "file": "src/one.txt", "line": 1, "evidence": "e", "action": "note"}])


def invalid_review_retried(tmp_path):
    repo = make_repo(tmp_path)
    built(drive(repo, [*HAPPY[:3], INVALID_REVIEW, REVIEW, *PRACTICE]))
    first, second = call_inputs(tmp_path / "work", "review")
    assert "problems" not in first and "- The last report's problems: /findings/0: kind None" in second, second


def invalid_review_twice_halts(tmp_path):
    repo = make_repo(tmp_path)
    result = drive(repo, [*HAPPY[:3], INVALID_REVIEW, INVALID_REVIEW])
    assert result.returncode == 10 and halt(repo)[0] == "review-invalid", result.stdout + result.stderr
    assert calls(repo) == 5
    first, second = call_inputs(tmp_path / "work", "review")
    assert "problems" not in first and "- The last report's problems: /findings/0: kind None" in second, second


SCENARIOS = [happy_path, halt_and_resume, stall, refused_call, fix_and_move, review_rounds, review_restart,
             suite_reuse, plan_outside, self_hosting, snapshot_before_pd, blocked_by_earlier_stage,
             invalid_review_retried, invalid_review_twice_halts]


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[f.__name__ for f in SCENARIOS])
def test_run_throughs(scenario, tmp_path):
    scenario(tmp_path)


FEED_LABEL = re.compile(r"^\[[a-z][a-z0-9.-]*-(l|m|h|script)\] ")


def test_feed_labels(tmp_path):
    repo = make_repo(tmp_path)
    built(drive(repo, HAPPY))
    lines = (tmp_path / "work" / "feed.log").read_text().splitlines()
    assert [x for x in lines if not FEED_LABEL.match(x)] == []
    labels = {x.split("] ", 1)[0] + "]" for x in lines}
    assert {"[driver-script]", "[check-01.1-script]"} <= labels
    assert any(x.startswith("[build-01.1-") for x in labels) and any(x.startswith("[review-01-") for x in labels)


def test_structured_reports_written(tmp_path):
    repo = make_repo(tmp_path)
    wrong = {"needs": "a new contract", "paths": [], "why": "the contract is wrong"}
    finding = {"type": "bug", "severity": "should-fix", "stage": "01.1", "file": "src/one.txt", "line": 1,
               "evidence": "e", "action": "fix"}
    steps = [{"structured": revise_report("unchanged")},
             {"files": {"src/one.txt": "one\n"}, "structured": build_report(result="stopped", reason=wrong)},
             {"brief": {PHASE + "/01.1.json": {"revision": 2}},
              "structured": revise_report("revised", PHASE + "/01.1.json")},
             {"files": {"src/one.txt": "one\n"}, "structured": build_report("src/one.txt")},
             {"files": {"src/two.txt": "two\n"}, "structured": build_report("src/two.txt")},
             review_step(findings=[finding]), *PRACTICE,
             {"files": {"src/one.txt": "one, fixed\n"}, "structured": build_report("src/one.txt")}]
    result = drive(repo, steps)
    folders = [p for p in (tmp_path / "work").iterdir()
               if re.fullmatch(r"\d+-(prepare|revise|build-01\.[12]|fix-01\.1)", p.name)]
    assert {"prepare", "revise", "build-01.1", "build-01.2", "fix-01.1"} == {p.name.split("-", 1)[1] for p in folders}
    for folder in folders:
        report = json.loads((folder / "report.json").read_text())
        assert validate(report, call_schema(folder.name.split("-")[1])) == [], folder.name
        text = (folder / "report.md").read_text()
        assert all(f["path"] in text for f in report["files"]), folder.name
    built(result)
    stopped = read(repo, "01.1.json")["record"]["attempts"][0]
    assert stopped["result"] == "rejected" and "the contract is wrong" in stopped["why"], stopped
    [problem] = call_inputs(tmp_path / "work", "revise")
    assert "the contract is wrong" in problem, problem


def test_review_from_structured_output(tmp_path):
    repo = make_repo(tmp_path)
    bug = {"type": "bug", "severity": "blocking", "stage": "01.1", "file": "src/one.txt", "line": 1,
           "evidence": "e", "action": "note", "fix_paths": [], "removes": []}
    broken = {**practice_finding("structure", "pattern", "low", action="note"), "kind": None, "level": None, "size": None}
    noted = {**practice_finding("structure", "pattern", "low", action="note"), "size": None}
    steps = [*HAPPY[:3], review_report("not-ready", bug), review_report("ready", broken), review_report("ready", noted)]
    drive(repo, steps)
    assert read(repo, "review.json") == {"findings": [bug], "verdict": "not-ready"}
    assert read(repo, "review-structure.json") == {"findings": [{k: v for k, v in noted.items() if k != "size"}],
                                                   "verdict": "ready"}
    work = tmp_path / "work"
    for label, kind in (("review", "conformance"), ("review-structure", "structure")):
        folder = [p for p in sorted(work.iterdir(), key=lambda p: (len(p.name), p.name))
                  if p.is_dir() and p.name.split("-", 1)[1] == label][-1]
        assert validate(json.loads((folder / "report.json").read_text()), call_schema(kind)) == [], label
    first, second = call_inputs(work, "review-structure")
    assert "- The last report's problems:" not in first and "- The last report's problems:" in second, second
    twice = make_repo(tmp_path / "twice")
    result = drive(twice, [*HAPPY[:3], review_report("ready", broken), review_report("ready", broken)])
    assert result.returncode == 10 and halt(twice)[0] == "review-invalid", result.stdout + result.stderr


CONFORMANCE = {"type": "bug", "severity": "should-fix", "stage": "01.1", "file": "src/one.txt", "line": 1,
               "evidence": "e", "action": "fix"}


def call_labels(work):
    """The labels of the call folders in work, by call number."""
    return [p.name.split("-", 1)[1] for p in sorted(call_folders(work), key=lambda p: int(p.name.split("-")[0]))]


def test_fix_paths_moved(tmp_path):
    repo = make_repo(tmp_path)
    fixed = {"files": {"src/two.txt": "two, fixed\n"}, "structured": build_report("src/two.txt")}
    finding = {**CONFORMANCE, "fix_paths": ["src/two.txt"]}
    built(drive(repo, [*HAPPY[:3], review_step(findings=[finding]), *PRACTICE, fixed]))
    labels = call_labels(tmp_path / "work")
    assert [x for x in labels if x.startswith("fix-")] == ["fix-01.2"], labels
    assert "src/two.txt" in git(repo, "log", "--grep=Fixes-Stage: 01.2", "--name-only", "--format=")


def test_fix_paths_outside_revised(tmp_path):
    repo = make_repo(tmp_path)
    reopen = {"brief": {PHASE + "/01.1.json": {"revision": 2}},
              "structured": revise_report("revised", PHASE + "/01.1.json")}
    finding = {**CONFORMANCE, "fix_paths": ["src/three.txt"]}
    steps = [*HAPPY[:3], review_step(findings=[finding]), *PRACTICE, reopen, BUILD_ONE, REVIEW]
    drive(repo, steps)
    labels = call_labels(tmp_path / "work")
    assert "revise" in labels and "fix-01.1" not in labels, labels
    assert labels[labels.index("review-structure") + 1] == "revise", labels
    [problem] = call_inputs(tmp_path / "work", "revise")
    assert "- Problem:" in problem and "src/three.txt" in problem, problem
    assert read(repo, "phase.json")["record"]["review_restarts"] == 1


def test_removes_contract_plan_gap(tmp_path):
    one = {"kind": "format", "name": "one", "shape": "src/one.txt's text", "used_by": ["disk"]}
    providing = {**STAGES["01.1"], "brief": {**STAGES["01.1"]["brief"], "provides": [one]}}
    repo = make_repo(tmp_path, {**STAGES, "01.1": providing})
    finding = {**CONFORMANCE, "type": "unneeded-code", "action": "remove", "fix_paths": ["src/one.txt"],
               "removes": ["one"]}
    result = drive(repo, [*HAPPY[:3], review_step(findings=[finding]), *PRACTICE])
    assert result.returncode == 10, result.stdout + result.stderr
    assert halt(repo) == ("plan-gap", "01.1") and read(repo, "phase.json")["record"]["halt"]["step"] == "fix"
    assert calls(repo) == 5
    assert {"index": 0, "status": "asked", "pass": "conformance", "round": 1} in read(repo, "phase.json")["record"][
        "findings"]


def test_review_without_fix_paths(tmp_path):
    note = {**CONFORMANCE, "action": "note"}
    for missing in ("fix_paths", "removes"):
        report = review_step(findings=[note])["structured"]
        omitted = {"structured": {**report, "findings": [{k: v for k, v in f.items() if k != missing}
                                                         for f in report["findings"]]}}
        repo = make_repo(tmp_path / missing)
        result = drive(repo, [*HAPPY[:3], omitted])
        assert result.returncode == 10, result.stdout + result.stderr
        detail = read(repo, "phase.json")["record"]["halt"]["detail"]
        assert "fails its schema" in detail and f"missing {missing!r}" in detail, detail
    repo = make_repo(tmp_path / "both")
    built(drive(repo, [*HAPPY[:3], review_step(findings=[{**note, "fix_paths": [], "removes": []}]), *PRACTICE]))


def test_build_without_structured_report_halts(tmp_path):
    repo = make_repo(tmp_path)
    result = drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "structured": None}])
    assert result.returncode == 10, result.stdout + result.stderr
    found = read(repo, "phase.json")["record"]["halt"]
    assert (found["reason"], found["stage"]) == ("build-error", "01.1"), found
    assert "the build-01.1 call exited 0 without its structured report (report.json)" in found["detail"], found
    assert subjects(repo) == ["base"]

def handed(step, *lines):
    """The fake claude step with its structured report's handoff lines."""
    return {**step, "structured": {**step["structured"], "handoff": list(lines)}}


WRONG = {"needs": "a new contract", "paths": [], "why": "the contract is wrong"}
# prepare, a stopped build-01.1 with handoff lines, revise, both builds, review with a finding, structure and its fix
HANDED = [REVISED_NOTHING,
          handed({"files": {"src/one.txt": "one\n"}, "structured": build_report(result="stopped", reason=WRONG)},
                 "one stopped"),
          {"brief": {PHASE + "/01.1.json": {"revision": 2}}, "structured": revise_report("revised", PHASE + "/01.1.json")},
          handed(BUILD_ONE, "one is written", "two may read it"), BUILD_TWO,
          review_step(findings=[{"type": "bug", "severity": "should-fix", "stage": "01.1", "file": "src/one.txt",
                                 "line": 1, "evidence": "e", "action": "fix"}]), *PRACTICE,
          {"files": {"src/one.txt": "one, fixed\n"}, "structured": build_report("src/one.txt")}]
INPUTS_KINDS = {"prepare": "prepare", "revise": "revise", "build-01.1": "build", "build-01.2": "build",
                "fix-01.1": "fix", "review": "conformance", "review-structure": "structure"}


def inputs_record(folder):
    return json.loads((folder / "inputs.json").read_text())


def test_inputs_json_written(tmp_path):
    repo = make_repo(tmp_path)
    built(drive(repo, HANDED))
    folders = [p for p in call_folders(tmp_path / "work") if p.name.split("-", 1)[1] in INPUTS_KINDS]
    assert {p.name.split("-", 1)[1] for p in folders} == set(INPUTS_KINDS)
    shas = git(repo, "rev-list", "--all").split()
    # 01.1's build commit, before its fix's
    base, one = git(repo, "rev-list", "--max-parents=0", "HEAD").strip(), git(repo, "log", "--format=%H",
                                                                                "--grep=^01.1").split()[-1]
    for folder in folders:
        record, label = inputs_record(folder), folder.name.split("-", 1)[1]
        call = record["call"]
        assert set(call) == {"label", "kind", "stage", "model", "effort", "commit", "started"}, folder.name
        assert (call["label"], call["kind"]) == (label, INPUTS_KINDS[label]) and call["commit"] in shas, folder.name
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", call["started"]), call
        assert record["items"] and all(x["name"] and x["source"] and "text" in x for x in record["items"]), folder.name
        assert record["sizes"]["prompt"] == len((folder / "inputs.md").read_text()), folder.name
        if label.startswith("build-"):
            toc = (folder / "context.md").read_text().split("\n\n")[1]
            assert re.findall(r"(?m)^\d+\. (.+) \(line \d+\)$", toc) == [x["title"] for x in record["reference"]]
    commits = {p.name.split("-", 1)[1]: inputs_record(p)["call"]["commit"] for p in folders}  # the last of each
    first = next(p for p in folders if p.name.endswith("-build-01.1"))
    assert inputs_record(first)["call"]["commit"] == base and commits["build-01.2"] == one


def test_handoff_items_reach_later_calls(tmp_path):
    repo = make_repo(tmp_path)
    built(drive(repo, HANDED))
    work = tmp_path / "work"
    accepted = [p for p in call_folders(work) if p.name.endswith("-build-01.1")][-1]
    [two] = [p for p in call_folders(work) if p.name.endswith("-build-01.2")]
    ran = inputs_record(accepted)["call"]
    items = [h for h in inputs_record(two)["handoffs"] if h["label"] == "build-01.1"]
    assert [(h["failed"], h["lines"]) for h in items] == [(True, ["one stopped"]),
                                                           (False, ["one is written", "two may read it"])], items
    item = items[1]
    assert (item["phase"], item["stage"], item["model"], item["effort"], item["commit"]) == (
        "01", "01.1", ran["model"], ran["effort"], ran["commit"])
    shown = (two / "inputs.md").read_text()
    assert "one is written\ntwo may read it" in shown and "one stopped" in shown, shown


def full_table(repo, build=BUILD):
    """The repository's models.md from haiku, sonnet and opus on the plugin's table, and its build.json, committed."""
    plan = repo / PLAN_DIR
    (plan / "models-available.json").write_text(json.dumps(
        {**AVAILABLE, "models": [{"id": m, "efforts": ["low", "medium", "high"]} for m in ("haiku", "sonnet", "opus")]}))
    subprocess.run([sys.executable, "-m", "pd.cli.select_models", plan / "models-available.json", "--out",
                    plan / "models.md"], env={**os.environ, "PYTHONPATH": str(PLUGIN)}, check=True, capture_output=True)
    (plan / "build.json").write_text(json.dumps(build))
    git(repo, "commit", "-q", "-am", "tiers")


def test_prepare_and_revise_tiers(tmp_path):
    # coding 2 with comprehension 0 routes both stages to sonnet high, rated coding 2, so prepare takes its floor,
    # tier 1; 01.2's builder stops, and the revise takes the comprehension 2 and context 2 tier, opus medium
    one = stage("Write one", "first", "src/one.txt", STAGES["01.1"]["brief"]["tests"])
    two = stage("Write two", "after 01.1", "src/two.txt")
    one["brief"]["model_basis"].update(P=2, J=2)
    two["brief"]["model_basis"].update(P=2, J=2)
    repo = make_repo(tmp_path, {"01.1": one, "01.2": two})
    full_table(repo)
    stopped = {"structured": stopped_report("cannot")}
    revised = {"brief": {PHASE + "/01.2.json": {"revision": 2}}, "structured": revise_report("revised", PHASE + "/01.2.json")}
    built(drive(repo, [REVISED_NOTHING, BUILD_ONE, stopped, revised, BUILD_TWO, REVIEW, *PRACTICE],
                table=PLUGIN / "models.json"))
    runs = read(repo, "phase.json")["record"]["runs"]
    assert [(x["stage"], x["model"], x["effort"]) for x in runs if x["stage"] in ("prepare", "revise")] == [
        ("prepare", "sonnet", "high"), ("revise", "opus", "medium")]
    assert next((x["model"], x["effort"]) for x in read(repo, "01.2.json")["record"]["attempts"]) == ("sonnet", "high")
    trailers = git(repo, "log", "--grep=Stage: 01.1", "--format=%B")
    assert "Model: sonnet" in trailers and "Effort: high" in trailers, trailers


def docs_stage():
    """Docs phase 02's stage: a layered plan's full brief, with no items to answer."""
    notes = stage("Write notes", "first", "docs/notes.md")
    return {**notes, "brief": {**notes["brief"], "item_answers": []}}


def test_prepare_writes_outline_briefs(tmp_path):
    # format 3: 01.1 holds only its outline, so one brief call writes its brief before any build; 01.2's full brief
    # gets none and is left as it was; docs phase 02 is not run
    load = {"pattern": {"where": "src/base.txt:1", "shows": "base"}, "choices": [], "relies_on": [], "semantics": [],
            "after_run": False, "retires": []}
    layered = {"load": load, "item_answers": []}
    full = {**{k: v for k, v in STAGES["01.1"]["brief"].items() if k != "model_basis"}, **layered, "kind": "interfaces"}
    outline = {**{k: full[k] for k in ("revision", "title", "kind", "order", "files", "provides", "uses", "load",
                                       "tests")}, "answers": []}
    two = {k: v for k, v in STAGES["01.2"]["brief"].items() if k != "model_basis"}
    listed = [{"path": f"src/{n}.txt", "action": "create", "lines": "under 30"} for n in ("one", "two")]
    plan = {**PLAN, "format": 3, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}],
            "phases": [{**PLAN["phases"][0], "kind": "work", "provides": [], "files": listed},
                       {"phase": "02", "dir": "02-docs", "name": "Docs", "kind": "docs", "depends_on": ["01"]}]}
    notes = docs_stage()
    repo = make_repo(tmp_path, {"01.1": {"brief": outline, "record": {}},
                                "01.2": {"brief": {**two, **layered, "kind": "internals"}, "record": {}}}, plan,
                     {"02-docs/phase.json": PHASE_JSON, "02-docs/02.1.json": notes})
    before = read(repo, "01.2.json")["brief"]
    # the first brief changes a locked field and fails its gate; the retry sees the outline and the problem
    stage_file, between = repo / PHASE / "01.1.json", tmp_path / "between.json"
    # the retry leaves out files and the optional kind, which the driver copies from the outline
    draft = {k: v for k, v in full.items() if k != "item_answers"}  # no items: no items step, item_answers []
    retry = {"structured": {"brief": {k: v for k, v in draft.items() if k not in ("files", "kind")}},
             "run": [f"cp '{stage_file}' '{between}'"]}
    result = drive(repo, [{"structured": {"brief": {**draft, "title": "Renamed"}}}, retry, *HAPPY])
    built(result)
    assert calls(repo) == len(HAPPY) + 2
    assert json.loads(between.read_text())["brief"] == outline
    [first] = call_inputs(tmp_path / "work", "brief-01.1")
    [second] = call_inputs(tmp_path / "work", "brief-01.1-retry")
    assert "- Plan-check problems:" not in first and "- Plan-check problems:" in second, second
    assert call_labels(tmp_path / "work")[:2] == ["brief-01.1", "brief-01.1-retry"]
    in_order(result, ["[driver-script] phase 01-demo: start", "[driver-script] prepare: an open assumption",
                      "[driver-script] stage 01.1: build"])
    brief = [x for x in result.stderr.splitlines() if x.startswith("[driver-script] brief")]
    assert result.stderr.index(brief[0]) < result.stderr.index("[driver-script] prepare: an open assumption"), result.stderr
    assert read(repo, "01.1.json")["brief"] == full
    assert read(repo, "01.2.json")["brief"] == before
    runs = json.loads((repo / PLAN_DIR / "planning.json").read_text())["runs"]
    assert [(x["layer"], x["stage"], x["step"], x["result"], bool(x["gate"])) for x in runs] == [
        ("brief", "01.1", "draft", "failed", True), ("brief", "01.1", "retry", "accepted", False)]
    assert runs[0]["session"] == runs[1]["session"]


def item_answer(id, verdict, reason="r", command="", file=""):
    return {"id": id, "verdict": verdict, "reason": reason, "command": command, "file": file}


def drafted(brief, answers):
    """A brief try's fake steps: the draft returning brief, then its items step returning answers."""
    return [{"structured": {"brief": brief}}, {"structured": {"item_answers": answers}}]


def test_brief_items_gate(tmp_path):
    """O1: the brief call lists its items; answers that leave k1 out, repeat it or name k9 fail the gate quoting the
    ids, and the accepted retry's answers are recorded with the call's model and effort."""
    # three new modules and one relied-on module no check covers give span 4, tier 1: k1 for relies_on src/base, and
    # the one-fact, band-edge and unconnected candidates c1 to c3
    names = ("src/one.txt", "src/a.py", "src/b.py", "src/c.py")
    files = [{"path": p, "action": "create", "role": "a file", "lines": "under 30"} for p in names]
    load = {"pattern": {"where": "src/base.txt:1", "shows": "base"}, "choices": [], "semantics": [],
            "relies_on": [{"where": "src/base.txt:1", "shows": "base", "fact": "one is base's sibling"}],
            "after_run": False, "retires": []}
    full = {**{k: v for k, v in STAGES["01.1"]["brief"].items() if k != "model_basis"}, "files": files, "load": load,
            "kind": "interfaces"}
    outline = {**{k: full[k] for k in ("revision", "title", "kind", "order", "files", "provides", "uses", "load",
                                       "tests")}, "answers": []}
    listed = [{k: f[k] for k in ("path", "action", "lines")} for f in files]
    plan = {**PLAN, "format": 3, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}],
            "phases": [{**PLAN["phases"][0], "kind": "work", "provides": [], "files": listed},
                       {"phase": "02", "dir": "02-docs", "name": "Docs", "kind": "docs", "depends_on": ["01"]}]}
    repo = make_repo(tmp_path, {"01.1": {"brief": outline, "record": {}}}, plan,
                     {"02-docs/phase.json": PHASE_JSON, "02-docs/02.1.json": docs_stage()})
    full_table(repo)
    rest = [item_answer(c, "keep", "the split costs more") for c in ("c1", "c2", "c3")]
    kept = item_answer("k1", "kept", "nothing checks base")
    tries = [[kept, kept, item_answer("k9", "kept"), *rest], rest, [kept, *rest]]
    drive(repo, [*itertools.chain.from_iterable(drafted(full, a) for a in tries), REVISED_NOTHING],
          table=PLUGIN / "models.json")
    first = call_inputs(tmp_path / "work", "brief-01.1")[0]
    assert "- Items:" in first and '"id": "k1"' in first and '"id": "c1"' in first, first
    runs = json.loads((repo / PLAN_DIR / "planning.json").read_text())["runs"]
    assert [(x["step"], x["result"]) for x in runs] == [("draft", "drafted"), ("items", "failed")] + [
        ("retry", "drafted"), ("items", "failed")] + [("retry", "drafted"), ("items", "accepted")], runs
    assert len({(x["model"], x["effort"], x["tier"], x["session"]) for x in runs}) == 1, runs
    log = (repo.parent / "claude.log").read_text().splitlines()[1:7]  # after the version check, the brief's six steps
    assert [x.count("--resume") for x in log] == [0, 1, 1, 1, 1, 1], log
    first_gate, second_gate = ({p["kind"]: p["msg"] for p in x["gate"] if p["kind"].startswith("item")}
                               for x in runs[1:4:2])
    assert "k1" in first_gate["item-repeated"] and "k9" in first_gate["item-unknown"], runs
    assert "k1, c1, c2, c3" in first_gate["item-unknown"] and "k1" in second_gate["item-unanswered"], runs
    items = read(repo, "01.1.json")["record"]["items"]
    assert [x["id"] for x in items] == ["k1", "c1", "c2", "c3"]
    assert all(x["answer"]["verdict"] and x["answer"]["model"] and x["answer"]["effort"] for x in items), items


def reader_repo(tmp_path):
    """The repository of a layered phase 01 whose outline stage 01.1 retires old_limit, which the tracked
    tests/test_old.py quotes, and 01.1's full brief."""
    (tmp_path / "repo" / "tests").mkdir(parents=True)
    (tmp_path / "repo" / "tests" / "test_old.py").write_text('def test_old():\n    assert "old_limit"\n')
    load = {"pattern": None, "choices": [], "semantics": [], "relies_on": [], "after_run": False,
            "retires": ["old_limit"]}
    full = {**{k: v for k, v in STAGES["01.1"]["brief"].items() if k != "model_basis"}, "load": load,
            "kind": "interfaces"}
    outline = {**{k: full[k] for k in ("revision", "title", "kind", "order", "files", "provides", "uses", "load",
                                       "tests")}, "answers": []}
    listed = [{k: f[k] for k in ("path", "action", "lines")} for f in full["files"]]
    plan = {**PLAN, "format": 3, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}],
            "phases": [{**PLAN["phases"][0], "kind": "work", "provides": [], "files": listed},
                       {"phase": "02", "dir": "02-docs", "name": "Docs", "kind": "docs", "depends_on": ["01"]}]}
    repo = make_repo(tmp_path, {"01.1": {"brief": outline, "record": {}}}, plan,
                     {"02-docs/phase.json": PHASE_JSON, "02-docs/02.1.json": docs_stage()})
    return repo, full


def test_brief_reader_items(tmp_path):
    """O3: the brief call lists r1 for a tracked test file quoting the stage's retired name; an affected answer
    outside the stage's files fails the gate quoting r1, and the not_affected retry is accepted and recorded."""
    repo, full = reader_repo(tmp_path)
    tries = [[item_answer("r1", "affected", "it quotes old_limit", file="src/other.txt")],
             [item_answer("r1", "not_affected", "the test only quotes the name")]]
    drive(repo, [*itertools.chain.from_iterable(drafted(full, a) for a in tries), REVISED_NOTHING])
    first = call_inputs(tmp_path / "work", "brief-01.1")[0]
    assert '"id": "r1"' in first and "tests/test_old.py" in first, first
    runs = json.loads((repo / PLAN_DIR / "planning.json").read_text())["runs"]
    assert [x["result"] for x in runs] == ["drafted", "failed", "drafted", "accepted"], runs
    assert any(p["kind"] == "item-file" and "r1" in p["msg"] for p in runs[1]["gate"]), runs
    [reader] = [x for x in read(repo, "01.1.json")["record"]["items"] if x["id"] == "r1"]
    assert (reader["file"], reader["answer"]["verdict"]) == ("tests/test_old.py", "not_affected"), reader


def test_brief_reader_plan_gap(tmp_path):
    """An accepted brief answering r1 affected with file plan-gap halts the run plan-gap at prepare naming the reader,
    before any build, and planning.json's readers.prepare counts it affected."""
    repo, full = reader_repo(tmp_path)
    answers = [item_answer("r1", "affected", "the test asserts old_limit", file="plan-gap")]
    result = drive(repo, drafted(full, answers))
    assert result.returncode == 10 and halt(repo) == ("plan-gap", "01.1"), result.stdout + result.stderr
    found = read(repo, "phase.json")["record"]["halt"]
    assert found["step"] == "prepare" and "r1" in found["detail"] and "tests/test_old.py" in found["detail"], found
    assert calls(repo) == 2 and not read(repo, "01.1.json")["record"].get("attempts")
    planning = json.loads((repo / PLAN_DIR / "planning.json").read_text())
    assert planning["readers"]["prepare"] == {"total": 1, "affected": 1}, planning


@pytest.mark.xfail(strict=True, reason="prepare lists reader items until stage 01.3")
def test_brief_lists_no_readers(tmp_path):
    """O1: a brief call for a stage whose retired old_limit the tracked tests/test_old.py quotes lists no reader item,
    and the accepted brief adds no prepare entry to planning.json's readers."""
    repo, full = reader_repo(tmp_path)
    drive(repo, [{"structured": {"brief": full}}, REVISED_NOTHING])
    first = call_inputs(tmp_path / "work", "brief-01.1")[0]
    assert '"id": "r1"' not in first and '"kind": "reader"' not in first, first
    planning = json.loads((repo / PLAN_DIR / "planning.json").read_text())
    assert [x["result"] for x in planning["runs"]] == ["accepted"], planning
    assert "prepare" not in planning.get("readers", {}), planning


def fix_attempts(repo, sid="01.1"):
    return [x for x in read(repo, f"{sid}.json")["record"]["attempts"] if x["fix"]]


@pytest.mark.xfail(strict=True, reason="fix_tests names no test path until stage 01.4")
def test_fix_named_outside_test(tmp_path):
    """O2: a fix whose bug finding names tests/test_one.py in fix_paths may change it: accepted and committed."""
    repo = make_repo(tmp_path)
    finding = {**CONFORMANCE, "fix_paths": ["src/one.txt", "tests/test_one.py"]}
    fixed = {"files": {"src/one.txt": "one, fixed\n", "tests/test_one.py": "def test_a():\n    pass\n"},
             "structured": build_report("src/one.txt", "tests/test_one.py")}
    result = drive(repo, [*HAPPY[:3], review_step(findings=[finding]), *PRACTICE, fixed])
    built(result)
    [accepted] = [x for x in fix_attempts(repo) if x["result"] == "accepted"]
    assert accepted["tests_outside"] == ["tests/test_one.py"], accepted
    assert "tests/test_one.py" in git(repo, "show", "--name-only", "--format=", accepted["commit"]).split()
    assert "- 01.1: tests/test_one.py" in result.stdout.split("Fix test files:", 1)[1], result.stdout


@pytest.mark.xfail(strict=True, reason="a reopened rebuild may change any test until stage 01.4")
def test_fix_unnamed_outside_test_fails(tmp_path):
    """O3: a fix whose findings name only src/one.txt, and a reopened stage's rebuild, that change tests/test_two.py
    fail the gate as for any outside file."""
    repo = make_repo(tmp_path)
    finding = {**CONFORMANCE, "fix_paths": ["src/one.txt"]}
    stray = {"files": {"src/one.txt": "one, fixed\n", "tests/test_two.py": "def test_two():\n    pass\n"},
             "structured": build_report("src/one.txt", "tests/test_two.py")}
    reopen = {"brief": {PHASE + "/01.1.json": {"revision": 2}},
              "structured": revise_report("revised", PHASE + "/01.1.json")}
    # the stepped-up fixer stops, so the reviser reopens 01.1 for a rebuild
    drive(repo, [*HAPPY[:3], review_step(findings=[finding]), *PRACTICE, stray, {"structured": stopped_report("cannot")},
                 reopen, stray])
    why = "changed files outside the stage: tests/test_two.py"
    tried = [(x["revision"], x["result"], x["why"]) for x in fix_attempts(repo) if x["result"] != "rejected"]
    assert tried == [(1, "failed", why), (2, "failed", why)], fix_attempts(repo)


def driver_notes(repo):
    """The review findings of phase.json's noted findings entries that the driver wrote."""
    noted = [x for x in read(repo, "phase.json")["record"].get("findings", []) if x["status"] == "noted"]
    found = [read(repo, NAMES[entry_key(x)[:2]])["findings"][x["index"]] for x in noted]
    return [f for f in found if f.get("by") == "driver"]


@pytest.mark.xfail(strict=True, reason="no removed-test warning until stage 01.5")
def test_fix_removed_test_warned(tmp_path):
    """O4: a fix naming tests/test_one.py that deletes its test_b is committed, and the review gets a noted driver
    test finding naming it, kept after a later fix of 01.2 goes to the reviser and restarts the review."""
    (tmp_path / "repo" / "tests").mkdir(parents=True)
    (tmp_path / "repo" / "tests" / "test_one.py").write_text("def test_a():\n    pass\n\n\ndef test_b():\n    pass\n")
    repo = make_repo(tmp_path)
    finding = {**CONFORMANCE, "fix_paths": ["src/one.txt", "tests/test_one.py"]}
    high = practice_finding("structure", "limit", "high", severity="blocking", action="fix", stage="01.2",
                            file="src/two.txt")
    removes = {"files": {"src/one.txt": "one, fixed\n", "tests/test_one.py": "def test_a():\n    pass\n"},
               "structured": build_report("src/one.txt", "tests/test_one.py")}
    reopen = {"brief": {PHASE + "/01.2.json": {"revision": 2}},
              "structured": revise_report("revised", PHASE + "/01.2.json")}
    steps = [*HAPPY[:3], review_step(findings=[finding]), *practice(structure=[high]), removes,
             {"structured": stopped_report("cannot")}, reopen, BUILD_TWO, REVIEW, *PRACTICE]
    result = drive(repo, steps)
    built(result)
    [accepted] = [x for x in fix_attempts(repo) if x["result"] == "accepted"]
    assert "tests/test_one.py" in git(repo, "show", "--name-only", "--format=", accepted["commit"]).split()
    [note] = driver_notes(repo)
    assert {k: note[k] for k in ("type", "level", "action", "stage", "file")} == {
        "type": "test", "level": "medium", "action": "note", "stage": "01.1", "file": "tests/test_one.py"}, note
    assert "test_b" in note["evidence"], note
    assert all("test_b" not in json.dumps(x["measured"]) for x in read(repo, "01.1.json")["record"]["attempts"])
    listed = result.stdout.split("Review findings:", 1)[1].split("Fix test files:", 1)[0]
    assert "test_b" in listed, result.stdout


def test_practice_revise_tier(tmp_path):
    # 01.2's thinking 2 routes it to sonnet high, then opus medium; both builds leave a 40-statement function, a second
    # failure on a size kind, so the reviser takes the stage on the tier rated comprehension 2 and context 2
    two = stage("Write two", "after 01.1", "src/two.py")
    two["brief"]["model_basis"].update(K=2)
    repo = make_repo(tmp_path, {"01.1": STAGES["01.1"], "01.2": two})
    full_table(repo)
    big = {"files": {"src/two.py": "def f():\n" + "    x = 1\n" * 40}, "structured": build_report("src/two.py")}
    revised = {"brief": {PHASE + "/01.2.json": {"revision": 2}}, "structured": revise_report("revised", PHASE + "/01.2.json")}
    small = {"files": {"src/two.py": "x = 1\n"}, "structured": build_report("src/two.py")}
    built(drive(repo, [REVISED_NOTHING, BUILD_ONE, big, big, revised, small, REVIEW, *PRACTICE],
                table=PLUGIN / "models.json"))
    runs = read(repo, "phase.json")["record"]["runs"]
    assert [(x["model"], x["effort"]) for x in runs if x["stage"] == "revise"] == [("opus", "medium")]
    assert [(x["model"], x["effort"]) for x in read(repo, "01.2.json")["record"]["attempts"]][:2] == [
        ("sonnet", "high"), ("opus", "medium")]


def test_stage_pair_pins_build(tmp_path):
    # 01.2's coding 2 routes it to opus high; build.json pins it to sonnet high
    two = stage("Write two", "after 01.1", "src/two.txt")
    two["brief"]["model_basis"].update(P=2, J=2)
    repo = make_repo(tmp_path, {"01.1": STAGES["01.1"], "01.2": two})
    full_table(repo, {**BUILD, "stage_pairs": {"01.2": 3}})
    result = drive(repo, [], table=PLUGIN / "models.json")
    assert result.returncode == 2 and "stage_pairs must be an object of strings" in result.stderr, result.stderr
    full_table(repo, {**BUILD, "stage_pairs": {"01.2": "sonnet high"}})
    built(drive(repo, HAPPY, table=PLUGIN / "models.json"))
    [attempt] = read(repo, "01.2.json")["record"]["attempts"]
    assert (attempt["model"], attempt["effort"]) == ("sonnet", "high")


def cpu_seconds():
    """User and system time of this process and its waited-for children."""
    times = os.times()
    return times.user + times.system + times.children_user + times.children_system


def test_fast_and_no_old_script(tmp_path, monkeypatch):
    """O6: the happy path in-process is fast, reads the plugin settings and probes claude once, and loads and runs no
    old script. exec_module never enters sys.modules, so loads are recorded where a script file becomes a spec, and
    commands where the Runner runs or spawns them."""
    repo = make_repo(tmp_path)
    for k, v in fake_env(repo, HAPPY).items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(repo)
    reads, loaded, commands = [], [], []
    settings = models.plugin_settings
    monkeypatch.setattr(models, "plugin_settings", lambda say: reads.append(say) or settings(say))
    spec_from = importlib.util.spec_from_file_location
    monkeypatch.setattr(importlib.util, "spec_from_file_location",
                        lambda name, path, *a, **k: loaded.append(str(path)) or spec_from(name, path, *a, **k))
    for method in ("run", "spawn"):
        original = getattr(system.Runner, method)
        monkeypatch.setattr(system.Runner, method, lambda self, cmd, *a, _o=original, **k:
                            commands.append(" ".join(map(str, cmd))) or _o(self, cmd, *a, **k))
    # CPU time, not wall time: a loaded machine running the suite in parallel inflates the one but not the other
    start = cpu_seconds()
    code = run_phase.main([PHASE, "--repo", str(repo), "--table", str(TABLE), "--work", str(tmp_path / "work")])
    seconds = cpu_seconds() - start
    assert code == 0 and read(repo, "phase.json")["record"].get("built")
    assert seconds < 1, seconds
    probes = [x for x in (tmp_path / "claude.log").read_text().splitlines() if "--version" in x]
    assert len(reads) == 1 and len(probes) == 1, (reads, probes)
    old = re.compile(r"(^|[/\s])scripts/[^/\s]+\.py\b")
    assert [p for p in loaded if old.search(p)] == [] and [c for c in commands if old.search(c)] == []
    assert any("claude" in c for c in commands)
    assert not any("stage-stats.sh" in c for c in commands)
