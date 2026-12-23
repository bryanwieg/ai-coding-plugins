"""Whole phases driven by pd.cli.run_phase with the fake claude over a temporary git repository, and the plan, steps
and helpers other test modules build their runs from. The driver runs in this process."""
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

from conftest import refused_for_usage
from pd.cli import plan_check, run_phase, select_models
from pd.effects import usage
from pd.effects.system import Clock
from pd.render.assess import record_sections
from pd.render.planning import planning_report
from pd.services.assess import read_recorded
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


def build_report(*paths):
    """A build's or fix's structured report changing paths."""
    return {"result": "done", "reason": None, "files": [{"path": p, "change": "wrote it"} for p in paths],
            "done_when": [{"item": "it exists", "met": True, "how": "the check passed"}], "verified": VERIFIED,
            "deviations": [], "handoff": [], "process": None}


def revise_report(result, *paths):
    """A prepare's or reviser's structured report changing paths."""
    return {"result": result, "level": None, "reason": None, "files": [{"path": p, "change": "revised"} for p in paths],
            "verified": VERIFIED, "deviations": [], "handoff": [], "process": None}


# fake claude steps
REVISED_NOTHING = {"structured": revise_report("unchanged")}
BUILD_ONE = {"files": {"src/one.txt": "one\n"}, "structured": build_report("src/one.txt")}
BUILD_TWO = {"files": {"src/two.txt": "two\n"}, "structured": build_report("src/two.txt")}


def review_report(verdict, *findings):
    """A conformance or structure pass's structured report, with every finding's optional fields given as null and
    its fix_paths and removes, when not given, as empty."""
    nulls = {"size": None, "kind": None, "level": None, "fix_paths": [], "removes": []}
    return {"structured": {"verdict": verdict, "findings": [{**nulls, **f} for f in findings], "handoff": [], "process": None}}


def review_step(findings=()):
    return review_report("ready", *findings)


def practice():
    """The structure pass's step, with those findings."""
    return [review_report("ready")]


REVIEW, PRACTICE = review_step(), practice()
HAPPY = [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE]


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


def fake_env(repo, steps):
    """The environment of a driver run whose claude is the fake taking steps in order; each claude command line is
    logged to claude.log beside the repository."""
    tmp = repo.parent
    (tmp / "bin").mkdir(exist_ok=True)
    stub = tmp / "bin" / "claude"
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{tmp / "claude.log"}"\nexec sh "{FAKE_CLAUDE}" "$@"\n')
    stub.chmod(0o755)
    (tmp / "steps.json").write_text(json.dumps(steps))
    Path(f"{tmp / 'steps.json'}.calls").unlink(missing_ok=True)
    return {**GIT_ENV, "PATH": f"{tmp / 'bin'}:{os.environ['PATH']}", "FAKE_CLAUDE_PLAN": str(tmp / "steps.json")}


def drive(repo, steps, table=TABLE):
    """pd.cli.run_phase on the phase with the fake claude, run in this process, as a finished process. The fixture
    plan's records then pass their strict schemas."""
    env = {**fake_env(repo, steps), "PYTHONPATH": str(PLUGIN)}
    args = [str(x) for x in (PHASE, "--repo", repo, "--table", table, "--work", repo.parent / "work")]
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
    """The call folders in work, in call order."""
    return [p for p in sorted(work.iterdir(), key=lambda p: (len(p.name), p.name)) if p.is_dir()]


def call_inputs(work, label):
    """The inputs.md of each call folder in work with that label, in call order."""
    return [(p / "inputs.md").read_text() for p in call_folders(work) if p.name.split("-", 1)[1] == label]


def built(result):
    assert result.returncode == 0, result.stdout + result.stderr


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


def fix_attempts(repo):
    return [x for x in read(repo, "01.1.json")["record"]["attempts"] if x["fix"]]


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
    result = drive(repo, [HAPPY[0], *ends, *HAPPY[1:]], table=table)
    assert result.returncode == 0, result.stdout + result.stderr
    assert [(x["tool"], x["result"]) for x in read(repo, "01.1.json")["record"]["attempts"]] == attempts
    runs = read(repo, "phase.json")["record"]["runs"]
    assert [(x["tool"], x["exit"]) for x in runs if x["result"] == "moved"] == [("claude-code", exit)]


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_phase_run_keeps_the_users_uncommitted_work(tmp_path, claude_first):
    """A refused build that overwrote the user's uncommitted work is undone before the call moves to Codex."""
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
    retry = {**HAPPY[1], "run": [(f"cp src/user.txt {seen}/entry-user; cp notes.txt {seen}/entry-notes; "
                                  f"git show :src/user.txt > {seen}/entry-index; "
                                  f"ls added.txt > {seen}/entry-added 2>/dev/null || true")]}
    result = drive(repo, [HAPPY[0], agent, retry, *HAPPY[2:]], table=table)
    assert [(tmp_path / f"entry-{x}").read_bytes() for x in ("user", "notes", "index", "added")] == [
        b"user\n", b"mine\n", b"staged\n", b""]
    assert (repo / "src/user.txt").read_bytes() == b"user\n" and (repo / "notes.txt").read_bytes() == b"mine\n"
    assert git(repo, "show", ":src/user.txt") == "staged\n" and not (repo / "added.txt").exists()
    built(result)


# a codex that logs its arguments, reports a completed turn after a stall's exit status too and leaves its thread's
# transcript, none of which fake-codex.py does
CODEX_STUB = """#!{python}
import json, os, pathlib, subprocess, sys, uuid
with open({log!r}, "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
done = subprocess.run(["sh", {claude!r}], input=sys.stdin.read(), capture_output=True, text=True, check=False)
sys.stderr.write(done.stderr)
if done.returncode not in (0, 7):
    sys.exit(done.returncode)
answer = json.dumps(json.loads(done.stdout.splitlines()[-1]).get("structured_output"))
thread = str(uuid.uuid4())
sessions = pathlib.Path(os.environ["CODEX_HOME"], "sessions", "2026", "01", "01")
sessions.mkdir(parents=True, exist_ok=True)
(sessions / ("rollout-" + thread + ".jsonl")).touch()
for event in ({{"type": "thread.started", "thread_id": thread}},
              {{"type": "item.completed", "item": {{"id": "m", "type": "agent_message", "text": answer}}}},
              {{"type": "turn.completed", "usage": {{"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1}}}}):
    print(json.dumps(event))
sys.exit(done.returncode)
"""
# the transcript of a new claude session, so that a later call has one to continue; only inside the run's folders
TRANSCRIPT = """import json, os, pathlib
plan = pathlib.Path(os.environ["FAKE_CLAUDE_PLAN"])
argv = json.loads(open(str(plan) + ".calls").readlines()[-1])
config = pathlib.Path(os.environ.get("CLAUDE_CONFIG_DIR", "/"))
if "--session-id" in argv and config.resolve().is_relative_to(plan.parent.resolve()):
    (config / "projects" / "x").mkdir(parents=True, exist_ok=True)
    (config / "projects" / "x" / (argv[argv.index("--session-id") + 1] + ".jsonl")).touch()
"""
TOOL_NAMES = ("claude-code", "codex")


def transcribed(steps):
    command = shlex.join([sys.executable, "-c", TRANSCRIPT])
    return [{**step, "run": [*step.get("run", []), command]} for step in steps]


def first_on(tool, monkeypatch, tmp):
    """After claude_first's offer: tool is the one chosen first, and the codex on PATH is CODEX_STUB."""
    if tool == "codex":
        monkeypatch.setattr(usage, "screen_reading", lambda now: {"five_hour": (50.0, time.time() + 18000)})
        monkeypatch.setattr(usage, "codex_reading", lambda now: (None, {}))
    stub = tmp / "bin" / "codex"
    stub.write_text(CODEX_STUB.format(python=sys.executable, log=str(tmp / "codex.log"), claude=str(FAKE_CLAUDE)))
    stub.chmod(0o755)


def cut_off(tool, how):
    """The steps after which a call leaves tool: a usage refusal, or two stalls."""
    if how == "stalled":
        return [{"exit": 7}, {"exit": 7}]
    if tool == "claude-code":
        return [refused_for_usage()]
    return [{"exit": 1, "run": ["echo 'You hit your usage limit'"]}]


def launched(tmp):
    """(tool, arguments, prompt) of each fake call, in order."""
    log = tmp / "codex.log"
    codex = iter(log.read_text().splitlines() if log.exists() else [])
    found = []
    for call in map(json.loads, (tmp / "steps.json.calls").read_text().splitlines()):
        claude = "-p" in call
        found.append(("claude-code", call[:-2], call[-1]) if claude else ("codex", json.loads(next(codex)), call[-1]))
    return found


def continues(argv):
    return bool({"--resume", "--fork-session", "resume", "fork"} & set(argv))


def assert_one_move(output, label, tool, how):
    moved = [line for line in output.splitlines() if " moved: " in line]
    reason = "stalled" if how == "stalled" else "exhausted"
    assert len(moved) == 1 and f"{label} moved: {tool} {reason}" in moved[0], (moved, output)


def assert_inputs_kept(work, label):
    """The rerun after the moved call of label got every input line the refused one had."""
    # the rerun takes the name the refused call's folder had before it was set aside
    refused, = work.glob(f"*-{label}.rejected-*")
    rerun = work / refused.name.split(".rejected-")[0]
    lines = [set((p / "inputs.md").read_text().splitlines()) for p in (refused, rerun)]
    assert lines[0] <= lines[1], lines[0] - lines[1]


def assert_runs_once(repo, calls, how):
    """One planning run per call folder, no failed try, and a planning report that totals the calls made."""
    runs = json.loads((repo / "plan" / "planning.json").read_text())["runs"]
    # a stalled try's run names the folder as it was before it was set aside
    folders = [re.sub(r"\.stalled-\d+$", "", p.name) for p in call_folders(repo.parent / "work")]
    assert sorted(os.path.basename(r["folder"]) for r in runs) == sorted(folders)
    assert len(runs) == len(calls)
    results = [r["result"] for r in runs]
    assert results.count("moved") == 1 and results.count("stalled") == (how == "stalled"), results
    assert not {"failed", "error", "rejected"} & set(results), results
    report = planning_report(str(repo / "plan"))
    tools = [x[0] for x in calls]
    assert f"Calls: claude-code {tools.count('claude-code')}, codex {tools.count('codex')}" in report
    assert len([x for x in report if x.startswith("  - ") and " tokens, " in x]) == len(calls), report


def recorded_calls(repo):
    """Every attempt and run the phase's records hold."""
    attempts = [x for sid in STAGES for x in read(repo, f"{sid}.json")["record"].get("attempts", [])]
    return [*attempts, *read(repo, "phase.json")["record"]["runs"]]


def assert_totals(repo, output):
    """One record per call folder, and the phase report and the fact sheet total the records."""
    records = recorded_calls(repo)
    assert len(records) == len(call_folders(repo.parent / "work")) == len(launched(repo.parent)), records
    tools = [x[0] for x in launched(repo.parent)]
    assert f"Calls: claude-code {tools.count('claude-code')}, codex {tools.count('codex')}" in output.splitlines()
    table = record_sections(*read_recorded(str(repo / PLAN_DIR)))[2]
    rows = [[cell.strip() for cell in line.split("|")[1:-1]] for line in table[2:table.index("")]]
    known = {key: [x[key] for x in records if isinstance(x[key], (int, float))] for key in ("tokens", "cost")}
    assert sum(int(row[1]) for row in rows) == len(records)
    assert sum(int(row[2]) for row in rows) == pytest.approx(sum(known["tokens"]), abs=len(rows))
    assert sum(float(row[3][1:]) for row in rows) == pytest.approx(sum(known["cost"]), abs=0.01 * len(rows))
    assert [sum(int(row[i]) for row in rows) for i in (4, 5)] == [len(records) - len(known[k]) for k in known]


FIX_ONE = {"files": {"src/one.txt": "one, fixed\n"}, "structured": build_report("src/one.txt")}


@pytest.mark.parametrize(("target", "at"), [("build-01.1", 1), ("fix-01.1", 3 + len([REVIEW, *PRACTICE]))])
@pytest.mark.parametrize("how", ["refused", "stalled"])
@pytest.mark.parametrize("tool", TOOL_NAMES)
@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_phase_build_and_fix_move_between_tools(tmp_path, monkeypatch, claude_first, tool, how, target, at):
    _phase_moves(tmp_path / "run", monkeypatch, claude_first, (tool, how, target, at))


@pytest.mark.parametrize("tool", TOOL_NAMES)
@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_phase_build_waits_once_when_both_tools_refuse(tmp_path, monkeypatch, claude_first, tool):
    _both_out(tmp_path / "run", monkeypatch, claude_first, tool)


def _offered(tmp, monkeypatch, offer, tool):
    repo = make_repo(tmp)
    table = offer(repo, repo / PLAN_DIR, TABLE)
    first_on(tool, monkeypatch, tmp)
    return repo, table


def _phase_moves(tmp, monkeypatch, offer, case):
    tool, how, target, at = case
    repo, table = _offered(tmp, monkeypatch, offer, tool)
    steps = [*HAPPY[:3], review_step(findings=[CONFORMANCE]), *PRACTICE, FIX_ONE]
    result = drive(repo, transcribed([*steps[:at], *cut_off(tool, how), *steps[at:]]), table=table)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert_one_move(output, target, tool, how)
    calls = launched(tmp)
    other = TOOL_NAMES[1 - TOOL_NAMES.index(tool)]
    refusals = len(cut_off(tool, how))
    assert [x[0] for x in calls[at:at + refusals + 1]] == [*[tool] * refusals, other], calls
    assert not continues(calls[at + refusals][1]), calls[at + refusals][1]
    if target == "fix-01.1":
        assert continues(calls[at][1]), calls[at][1]
    assert_inputs_kept(tmp / "work", target)
    accepted = [x for x in recorded_calls(repo) if x.get("result") == "accepted" and "fix" in x]
    assert next(x["tool"] for x in accepted if x["fix"] == (target == "fix-01.1")) == other
    assert not [x for x in recorded_calls(repo) if x.get("result") == "failed"]
    assert_totals(repo, output)


def _both_out(tmp, monkeypatch, offer, tool):
    repo, table = _offered(tmp, monkeypatch, offer, tool)
    other = TOOL_NAMES[1 - TOOL_NAMES.index(tool)]
    slept = []
    monkeypatch.setattr(Clock, "now", lambda self: time.time() + sum(slept))
    monkeypatch.setattr(Clock, "sleep", lambda self, seconds: slept.append(seconds))
    steps = [HAPPY[0], *cut_off(tool, "refused"), *cut_off(other, "refused"), *HAPPY[1:]]
    result = drive(repo, steps, table=table)
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert len(slept) == 1 and len([x for x in output.splitlines() if "Waiting for a tool to return." in x]) == 1
    assert len([x for x in output.splitlines() if " moved: " in x]) == 2, output
    # codex's refusal names no reset, so it returns before claude's in an hour
    assert read(repo, "01.1.json")["record"]["attempts"][-1]["tool"] == "codex"
    assert_totals(repo, output)
