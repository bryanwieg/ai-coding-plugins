"""Run-throughs of pd.cli.run_phase with the fake claude, ported from tests/test_run_phase.py: each scenario
drives whole phases over a temporary git repository and checks what run-phase.py does. The driver runs in this
process, but where a scenario's repository tracks the plugin, which makes the driver re-execute itself."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest import mock


from pd.cli import plan_check, run_phase, select_models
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
    """The structure pass's step, with those findings."""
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
    assert all((repo / PHASE / n).exists() for n in ("review.json", "review-structure-1.json"))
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


SCENARIOS = [happy_path, halt_and_resume, fix_and_move, review_rounds, review_restart,
             suite_reuse, self_hosting]


CONFORMANCE = {"type": "bug", "severity": "should-fix", "stage": "01.1", "file": "src/one.txt", "line": 1,
               "evidence": "e", "action": "fix"}


def call_labels(work):
    """The labels of the call folders in work, by call number."""
    return [p.name.split("-", 1)[1] for p in sorted(call_folders(work), key=lambda p: int(p.name.split("-")[0]))]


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


def item_answer(id, verdict, reason="r", command="", file=""):
    return {"id": id, "verdict": verdict, "reason": reason, "command": command, "file": file}


def fix_attempts(repo, sid="01.1"):
    return [x for x in read(repo, f"{sid}.json")["record"]["attempts"] if x["fix"]]


def test_attempt_adding_a_test_fails(tmp_path):
    """A fix that adds a test function, even in a test file its finding names, fails the gate: builders write no
    tests."""
    repo = make_repo(tmp_path)
    finding = {**CONFORMANCE, "fix_paths": ["src/one.txt", "tests/test_one.py"]}
    adds = {"files": {"src/one.txt": "one, fixed\n", "tests/test_one.py": "def test_a():\n    pass\n"},
            "structured": build_report("src/one.txt", "tests/test_one.py")}
    drive(repo, [*HAPPY[:3], review_step(findings=[finding]), *PRACTICE, adds])
    assert [(x["result"], x["why"]) for x in fix_attempts(repo)][:1] == [
        ("failed", "adds tests: tests/test_one.py::test_a")], fix_attempts(repo)
