"""Today's gate scenarios, ported from tests/test_build_check.py: pd.cli.build_check over temporary git repositories,
in this process except where a scenario needs python3 -m."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import subprocess

import pytest

from pd.cli import build_check
from pd.data import files
from pd.data.plan import SCHEMAS, SKILLS, is_test
from pd.rules.stage_checks import revision_problems

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGIN / "scripts"
STAGE_FILE = re.compile(r"\d\d\.\d+\.json")
PLAN_DIR = "docs/plan"
PHASE = "docs/plan/01-demo"
PHASE_MD = PHASE + "/phase.md"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

PLAN = {"format": 2, "description": "Demo", "goal": "a and b exist.", "why": "w",
        "size": {"verdict": "full", "evidence": ["two stages"]},
        "outcomes": [{"id": "O1", "title": "a", "observable": "a exists", "how_to_check": "read it",
                      "sources": [{"doc": "spec", "section": "Goals", "quote": "a and b exist"}]}],
        "decisions": [], "existing": [],
        "phases": [{"phase": "01", "dir": "01-demo", "name": "Demo", "kind": "docs", "depends_on": []}]}

PHASE_JSON = {"brief": {"role": "r", "why": "w", "how": "h", "before": "nothing.", "after": "a and b exist.",
                        "assumptions": [], "test_budget": "1 s", "notes": []},
              "record": {}}


def stage(title, order, files, checks, basis, tests=()):
    return {"brief": {"revision": 1, "title": title, "kind": "docs", "order": order,
                      "files": [{**x, "lines": "under 30"} for x in files], "provides": [], "uses": [], "goal": title,
                      "context": {"builds_on": [], "code_read": [], "design": []},
                      "behaviour": [], "external_inputs": [], "tests": list(tests), "done_when": ["it exists"],
                      "checks": checks, "out_of_scope": [],
                      "model_basis": {**dict.fromkeys("JRCKPVS", 0), **basis}},
            "record": {}}


STAGES = {
    "01.1": stage("Write a", "first", [{"path": "src/a.txt", "action": "edit", "role": "a"},
                                       {"path": "src/done.txt", "action": "create", "role": "done"}],
                  ["test -f src/done.txt"], {"J": 1},
                  [{"test": "src/done.txt", "kind": "outcome", "action": "writes", "proves": "a exists",
                    "outcome": "O1"}]),
    "01.2": stage("Write b", "after 01.1", [{"path": "src/b.txt", "action": "edit", "role": "b"}], [], {"V": 2}),
}

REVIEW = {"findings": [], "verdict": "ready"}


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV},
                          capture_output=True, text=True, check=True).stdout


def write_json(path, data):
    path.write_text(json.dumps(data))


@pytest.fixture(autouse=True)
def git_env(monkeypatch):
    for k, v in GIT_ENV.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def repo(tmp_path):
    """A git repository with one commit holding a plan with one phase folder of two stage files."""
    r = tmp_path / "repo"
    (r / "src").mkdir(parents=True)
    (r / PHASE).mkdir(parents=True)
    (r / "src/a.txt").write_text("a\n")
    (r / "src/b.txt").write_text("b\n")
    (r / "src/other.txt").write_text("other\n")
    write_json(r / PLAN_DIR / "plan.json", PLAN)
    write_json(r / PHASE / "phase.json", PHASE_JSON)
    for sid, s in STAGES.items():
        write_json(r / PHASE / f"{sid}.json", s)
    git(r, "init", "-q")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "base")
    return r


def stage_file(repo, sid):
    return json.loads((repo / PHASE / f"{sid}.json").read_text())


def edit_brief(repo, sid, **fields):
    s = stage_file(repo, sid)
    write_json(repo / PHASE / f"{sid}.json", {**s, "brief": {**s["brief"], **fields}})


def strict_problems(repo):
    """Each phase.json and stage file of the fixture plan against its strict schema: (file, where, problem)."""
    phase_schema, stage_schema = (files.load_json(os.path.join(SKILLS, SCHEMAS[n])) for n in ("phase", "stage"))
    problems = []
    for pj in (repo / PLAN_DIR).glob("*/phase.json"):
        stages = sorted(p for p in pj.parent.iterdir() if STAGE_FILE.fullmatch(p.name))
        for path, schema in [(pj, phase_schema), *[(p, stage_schema) for p in stages]]:
            problems += [(str(path), *p) for p in files.validate(json.loads(path.read_text()), schema)]
    return problems


def in_process(repo, args):
    """pd.cli.build_check.main(args) run in REPO, as a finished process."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.chdir(repo), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = build_check.main(list(args))
        except SystemExit as e:
            code = e.code
    return subprocess.CompletedProcess(args, code, out.getvalue(), err.getvalue())


def bc(repo, *args, strict=True, path=None):
    """Run pd.cli.build_check: in this process, or with PATH as PYTHONPATH as python3 -m; with STRICT, the fixture
    plan's records then pass their strict schemas."""
    result = in_process(repo, args) if path is None else subprocess.run(
        ["python3", "-m", "pd.cli.build_check", *args], cwd=repo,
        env={**os.environ, **GIT_ENV, "PYTHONPATH": os.pathsep.join(map(str, path))}, check=False, capture_output=True,
        text=True)
    assert not strict or strict_problems(repo) == [], strict_problems(repo)
    return result


def record(repo, stage, model="opus", effort="high", code=0, tokens="1200", cost="0.40", *extra):
    return bc(repo, "record", PHASE, stage, "--tool", "claude-code", "--model", model, "--effort", effort,
              "--exit", str(code), "--tokens", tokens, "--cost", cost, *extra)


def build_a(repo):
    (repo / "src/a.txt").write_text("a2\n")
    (repo / "src/done.txt").write_text("done\n")


def message(repo, rev="HEAD"):
    return git(repo, "log", "-1", "--format=%B", rev)


def changed(repo, rev="HEAD"):
    return git(repo, "show", "--name-only", "--format=", rev).split()


def stats(repo):
    return subprocess.run(["sh", str(SCRIPTS / "stage-stats.sh"), "HEAD"], cwd=repo,
                          capture_output=True, text=True, check=True).stdout


def phase_md(repo):
    return (repo / PHASE_MD).read_text()


def accepted_stage_commit(repo, tmp_path, monkeypatch):
    assert bc(repo, "start", PHASE, path=(PLUGIN,)).returncode == 0  # the one run of python3 -m
    build_a(repo)
    result = record(repo, "01.1", "opus", "high", 0, "1200", "0.40", "--tool-calls", "7")
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["result"] == "accepted"
    assert [x["result"] for x in stage_file(repo, "01.1")["record"]["attempts"]] == ["accepted"]
    done = bc(repo, "commit", PHASE, "01.1", "--extra-trailer", "Co-Authored-By: x <x@example.invalid>")
    assert done.returncode == 0, done.stderr
    assert sorted(changed(repo)) == ["src/a.txt", "src/done.txt"]
    msg = message(repo)
    assert msg.startswith("01.1 Write a")
    for line in ("Stage: 01.1", f"Plan: {PHASE}", "Needs: coding:0,comprehension:0,context:0,thinking:0", "Tool: claude-code", "Model: opus",
                 "Effort: high", "Attempt: 1", "Tokens: 1200", "Cost: 0.40", "Tool-Calls: 7",
                 "Co-Authored-By: x <x@example.invalid>"):
        assert line in msg
    assert "| opus | high | claude-code | 1 | 1/1 |" in stats(repo)
    text = phase_md(repo)
    assert "| 01.1 | Write a | coding:0,comprehension:0,context:0,thinking:0 | first | done |" in text
    assert "Status: in progress (stages done: 01.1)" in text


def routed_needs_recorded(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    build_a(repo)
    routed = {"name": "Claude Opus 5.5 high", "needs": {"coding": 2, "comprehension": 1, "context": 0, "thinking": 1},
              "dims": {"reasoning": 2, "span": 5, "modules": 2, "context_lines": 400, "thinking": 1,
                       "change_lines": 90}}
    built = record(repo, "01.1", "opus", "high", 0, "1200", "0.40", "--routed", json.dumps(routed))
    assert built.returncode == 0, built.stdout + built.stderr
    assert stage_file(repo, "01.1")["record"]["attempts"][0]["routed"] == routed
    done = bc(repo, "commit", PHASE, "01.1")
    assert done.returncode == 0, done.stderr
    assert "Needs: coding:2,comprehension:1,context:0,thinking:1" in message(repo)


def record_times(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    build_a(repo)
    built = record(repo, "01.1", "opus", "high", 0, "1200", "0.40",
                   "--started", "2026-11-30T03:00:03Z", "--seconds", "90")
    assert built.returncode == 0, built.stdout + built.stderr
    assert all(isinstance(c["seconds"], int) for c in json.loads(built.stdout)["checks"])
    attempt = stage_file(repo, "01.1")["record"]["attempts"][0]
    assert (attempt["started"], attempt["seconds"]) == ("2026-11-30T03:00:03Z", 90)
    assert attempt["check_started"].endswith("Z") and isinstance(attempt["check_seconds"], int)
    assert record(repo, "review", "opus", "high", 0, "100", "0.10",
                  "--started", "2026-11-30T03:05:00Z", "--seconds", "12").returncode == 0
    assert record(repo, "prepare").returncode == 0
    runs = json.loads((repo / PHASE / "phase.json").read_text())["record"]["runs"]
    assert (runs[0]["started"], runs[0]["seconds"]) == ("2026-11-30T03:05:00Z", 12)
    assert "started" not in runs[1] and "seconds" not in runs[1]
    assert record(repo, "01.2").returncode == 0
    plain = stage_file(repo, "01.2")["record"]["attempts"][0]
    assert not {"started", "seconds", "check_started", "check_seconds"} & plain.keys()
    assert bc(repo, "spend", PHASE).returncode == 0


def record_feedback(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    assert record(repo, "01.1", "opus", "high", 3, "1200", "0.40", "--feedback", "x").returncode == 4
    assert record(repo, "01.2").returncode == 0
    assert record(repo, "review", "opus", "high", 0, "100", "0.10",
                  "--feedback", "y", "--why", "Result: unchanged").returncode == 0
    assert record(repo, "prepare").returncode == 0
    assert stage_file(repo, "01.1")["record"]["attempts"][0]["feedback"] == "x"
    assert "feedback" not in stage_file(repo, "01.2")["record"]["attempts"][0]
    runs = json.loads((repo / PHASE / "phase.json").read_text())["record"]["runs"]
    assert (runs[0]["feedback"], runs[0]["why"]) == ("y", "Result: unchanged")
    assert "feedback" not in runs[1] and runs[1]["why"] == ""


def counting_call(repo, tmp_path, monkeypatch, check):
    """Start the phase with 01.1's check CHECK, inside a call whose commands folder is set; the call's checks.json."""
    edit_brief(repo, "01.1", checks=[check])
    git(repo, "commit", "-qam", "count check runs")
    assert bc(repo, "start", PHASE).returncode == 0
    (tmp_path / "call/commands").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_BUILD_COMMANDS", str(tmp_path / "call/commands"))
    return tmp_path / "call/checks.json"


def record_reuses_checks(repo, tmp_path, monkeypatch):
    ran = tmp_path / "ran"
    result = counting_call(repo, tmp_path, monkeypatch, f"echo run >> {ran} && test -f src/done.txt")
    build_a(repo)
    checked = bc(repo, "checks", PHASE, "01.1")
    assert checked.returncode == 0 and "exit 0" in checked.stderr, checked.stderr
    assert json.loads(result.read_text())["stage"] == "01.1"
    built = record(repo, "01.1", "opus", "high", 0, "1200", "0.40", "--reuse", str(result), "--live")
    assert built.returncode == 0, built.stdout + built.stderr
    assert ran.read_text() == "run\n"
    assert "[check-01.1-script] reused" in built.stderr
    attempt = stage_file(repo, "01.1")["record"]["attempts"][0]
    assert (attempt["result"], attempt["checks_reused"], attempt["check_seconds"]) == ("accepted", True, 0)


def record_reruns_stale_checks(repo, tmp_path, monkeypatch):
    ran, fail = tmp_path / "ran", tmp_path / "fail"
    result = counting_call(repo, tmp_path, monkeypatch, f"echo run >> {ran} && test ! -f {fail}")
    build_a(repo)
    fail.write_text("")  # outside the tree: the failed run has the tree's fingerprint
    failed = bc(repo, "checks", PHASE, "01.1")
    assert failed.returncode == 1 and "exit 1" in failed.stderr, failed.stderr
    fail.unlink()
    assert record(repo, "01.1", "opus", "high", 0, "1200", "0.40", "--reuse", str(result)).returncode == 0
    assert ran.read_text() == "run\n" * 2
    assert bc(repo, "checks", PHASE, "01.1").returncode == 0
    (repo / "src/a.txt").write_text("a3\n")
    assert record(repo, "01.1", "opus", "high", 0, "1200", "0.40", "--reuse", str(result)).returncode == 0
    assert ran.read_text() == "run\n" * 4
    assert not any(x.get("checks_reused") for x in stage_file(repo, "01.1")["record"]["attempts"])


def output_speed(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    build_a(repo)
    assert record(repo, "01.1", "opus", "high", 0, "1200", "0.40",
                  "--output-tokens", "300", "--model-seconds", "3").returncode == 0
    attempt = stage_file(repo, "01.1")["record"]["attempts"][0]
    assert (attempt["output_tokens"], attempt["model_seconds"]) == (300, 3)
    assert bc(repo, "commit", PHASE, "01.1").returncode == 0
    assert "Output-Tokens: 300\nModel-Seconds: 3" in message(repo)
    report = stats(repo)
    assert "| Wasted | Per stage | Out tok/s |" in report
    assert "| 0 | 1200 | 100 |" in report and report.count("| 100 |") == 2, report  # the model's row and All


def stats_time_column(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    build_a(repo)
    assert record(repo, "01.1", "opus", "high", 0, "1200", "0.40",
                  "--started", "2026-11-30T03:00:03Z", "--seconds", "90").returncode == 0
    assert stage_file(repo, "01.1")["record"]["attempts"][0]["seconds"] == 90
    assert bc(repo, "commit", PHASE, "01.1").returncode == 0
    assert "Seconds: 90" in message(repo)
    report = stats(repo)
    assert "| Tokens spent | Time | Beyond pack | Test runs | Wasted |" in report
    assert "| opus | high | claude-code | 1 | 1/1 | 1/1 | 0 | 0 | 1200 | 1.5 | 0 (+1 unknown) | 0 (+1 unknown) | 0 | 1200 |" in report


def stats_measures_and_plans(repo, tmp_path, monkeypatch):
    def commit(*trailers):
        git(repo, "commit", "-q", "--allow-empty", "-m", "s", "-m", "\n".join(trailers))
    commit("Stage: 01.1", "Plan: a/01-x", "Model: opus", "Effort: high", "Tokens: 100",
           "Beyond-Pack: 10", "Test-Runs: 2")
    commit("Stage: 01.1", "Plan: b/01-x", "Model: sonnet", "Effort: high", "Tokens: 100",
           "Beyond-Pack: 5", "Test-Runs: 1")
    commit("Fixes-Stage: 01.1", "Plan: b/01-x", "Model: sonnet", "Effort: high", "Tokens: 50",
           "Beyond-Pack: unknown", "Test-Runs: 3")
    report = stats(repo)
    assert "| opus | high | - | 1 | 1/1 | 1/1 | 0 | 0 | 100 | 0.0 (+1 unknown) | 10 | 2 | 0 | 100 |" in report
    assert "| sonnet | high | - | 1 | 1/1 | 0/1 | 0 | 1 | 150 | 0.0 (+2 unknown) | 5 (+1 unknown) | 4 | 0 | 100 |" in report
    assert "| **All** | | | 2 | 2/2 | 1/2 | 0 | 1 | 250 | 0.0 (+3 unknown) | 15 (+1 unknown) | 6 | 0 | |" in report, report
    # a fix without a Plan trailer matches by stage id alone
    commit("Stage: 02.1", "Model: opus", "Effort: high", "Tokens: 1")
    commit("Fixes-Stage: 02.1", "Model: opus", "Effort: high", "Tokens: 1")
    assert "- 02.1 (built by opus high)" in stats(repo)


def record_measures(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    build_a(repo)
    assert record(repo, "01.1", "opus", "high", 0, "1200", "0.40",
                  "--seconds", "90", "--beyond-pack", "10", "--test-runs", "2").returncode == 0
    attempt = stage_file(repo, "01.1")["record"]["attempts"][0]
    assert (attempt["beyond_pack"], attempt["test_runs"]) == (10, 2)
    assert bc(repo, "commit", PHASE, "01.1").returncode == 0
    assert "Seconds: 90\nBeyond-Pack: 10\nTest-Runs: 2" in message(repo)
    assert record(repo, "review", "opus", "high", 0, "100", "0.10",
                  "--beyond-pack", "3", "--test-runs", "0").returncode == 0
    assert record(repo, "prepare").returncode == 0
    runs = json.loads((repo / PHASE / "phase.json").read_text())["record"]["runs"]
    assert (runs[0]["beyond_pack"], runs[0]["test_runs"]) == (3, 0)
    assert not {"beyond_pack", "test_runs"} & runs[1].keys()
    assert record(repo, "01.2", "opus", "high", 0, "1200", "0.40", "--beyond-pack", "-1").returncode == 2
    (repo / "src/b.txt").write_text("b2\n")
    assert record(repo, "01.2").returncode == 0
    assert not {"beyond_pack", "test_runs"} & stage_file(repo, "01.2")["record"]["attempts"][0].keys()
    assert bc(repo, "commit", PHASE, "01.2").returncode == 0
    assert "Seconds: unknown\nBeyond-Pack: unknown\nTest-Runs: unknown" in message(repo)


# a sitecustomize ahead of the plugin on PYTHONPATH: the command's measurer records its arguments and finds
# MEASURE_FINDINGS
STUB_MEASURE = """
import json, os
import pd.measure

def measure(top, base, paths, settings, scope):
    with open(os.environ["MEASURE_ARGS"], "w") as f:
        json.dump([base, paths, settings, scope], f)
    return {"findings": json.loads(os.environ["MEASURE_FINDINGS"]), "not_measured": []}

pd.measure.measure = measure
"""


def finding(level):
    return {"kind": "limit", "file": "src/a.txt", "line": 1, "name": "f", "metric": "statements", "value": 40,
            "limit": 25, "level": level, "edited": False, "detail": ""}


def record_saves_measured(repo, tmp_path, monkeypatch):
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "sitecustomize.py").write_text(STUB_MEASURE)
    build = {"instructions": [], "subject_suffix": "", "trailers": [], "suite": "pytest", "limits": {"params": 9}}
    write_json(repo / PLAN_DIR / "build.json", build)
    write_json(repo / PLAN_DIR / "plan.json", {**PLAN, "existing": [
        {"kind": "function", "name": "run", "shape": "run()", "path": "src/mod.py:40"}]})
    allow = [{"where": "src/a.txt:f", "metric": "params", "value": 8, "why": "w",
              "cites": {"where": "src/mod.py:40", "shows": "s"}}]
    edit_brief(repo, "01.1", allow=allow, uses=["run"])
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "measured brief")
    assert bc(repo, "start", PHASE).returncode == 0
    build_a(repo)
    monkeypatch.setenv("MEASURE_ARGS", str(tmp_path / "args.json"))

    def stub_record(*findings):
        monkeypatch.setenv("MEASURE_FINDINGS", json.dumps(list(findings)))
        return bc(repo, "record", PHASE, "01.1", "--tool", "t", "--model", "opus", "--effort", "high", "--exit", "0",
                  "--tokens", "1", "--cost", "0.1", strict=False, path=(stub, PLUGIN))

    failed = stub_record(finding("high"), finding("low"))
    assert failed.returncode == 1, failed.stdout + failed.stderr
    assert json.loads(failed.stdout)["measured"] == [finding("high"), finding("low")]
    assert json.loads((tmp_path / "args.json").read_text()) == [
        "HEAD", ["src/a.txt", "src/done.txt"], {"helpers": [], "limits": {"params": 9}, "reference": [], "premium_reviser": True, "fail_level": "high",
                                                    "check_rules": [], "linters": []},
        {"allow": allow, "contract_paths": ["src/mod.py"], "provided": []}]
    accepted = stub_record(finding("medium"))
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    first, second = stage_file(repo, "01.1")["record"]["attempts"]
    assert (first["result"], first["why"], first["measured"]) == ("failed", "measured",
                                                                 [finding("high"), finding("low")])
    assert (second["result"], second["measured"]) == ("accepted", [finding("medium")])


def outside_change_fails(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    build_a(repo)
    (repo / "src/other.txt").write_text("changed\n")
    (repo / "src/__pycache__").mkdir()
    (repo / "src/__pycache__/x.pyc").write_text("cache")
    (repo / "src/b.txt").write_text("b2\n")  # stage 01.2 has no commit yet: not outside
    result = record(repo, "01.1")
    assert result.returncode == 1
    assert json.loads(result.stdout)["outside"] == ["src/other.txt"]


def failed_check_then_retry(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    (repo / "src/a.txt").write_text("a2\n")
    first = record(repo, "01.1", "haiku", "high", 0, "500", "0.10")
    assert first.returncode == 1
    assert "[check-" not in first.stderr
    live = record(repo, "01.1", "sonnet", "high", 0, "600", "0.20", "--live")
    assert live.returncode == 1
    assert live.stderr.splitlines() == ["[check-01.1-script] $ test -f src/done.txt", "[check-01.1-script] exit 1"]
    for run in (first, live):
        assert len(run.stdout.splitlines()) == 1
        assert [{k: c[k] for k in ("cmd", "exit")} for c in json.loads(run.stdout)["checks"]] == \
            [{"cmd": "test -f src/done.txt", "exit": 1}]
    (repo / "src/done.txt").write_text("done\n")
    second = record(repo, "01.1", "opus", "medium", 0, "900", "0.30")
    assert second.returncode == 0
    assert len(second.stdout.splitlines()) == 1
    assert bc(repo, "commit", PHASE, "01.1").returncode == 0
    msg = message(repo)
    assert "Attempt: 3" in msg
    assert "Earlier-Attempt: haiku high 500 ?s check failed" in msg
    assert "Earlier-Attempt: sonnet high 600 ?s check failed" in msg


def failed_check_keeps_tail(repo, tmp_path, monkeypatch):
    edit_brief(repo, "01.1", checks=["seq 30; false", "echo fine"])
    git(repo, "commit", "-qam", "noisy checks")
    bc(repo, "start", PHASE)
    (repo / "src/a.txt").write_text("a2\n")
    for model, live in (("haiku", ()), ("sonnet", ("--live",))):
        assert record(repo, "01.1", model, "high", 0, "500", "0.10", *live).returncode == 1
    tails = [[c["tail"] for c in x["checks"]] for x in stage_file(repo, "01.1")["record"]["attempts"]]
    want = ["\n".join(map(str, range(11, 31))), ""]
    assert tails == [want, want]


def can_try_refuses_repeat(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    (repo / "src/a.txt").write_text("a2\n")
    assert record(repo, "01.1", "opus", "high").returncode == 1
    assert record(repo, "01.1", "sonnet", "high", 1, "unknown", "unknown").returncode == 4
    assert bc(repo, "can-try", PHASE, "01.1", "opus", "high").returncode == 1
    assert bc(repo, "can-try", PHASE, "01.1", "sonnet", "high").returncode == 0
    assert bc(repo, "can-try", PHASE, "01.1", "fable", "low").returncode == 0


def premium_spend(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    build_a(repo)
    record(repo, "01.1", "fable", "low", 0, "800", "1.25", "--premium")
    record(repo, "review", "fable", "high", 0, "unknown", "unknown", "--cap", "3.00", "--premium")
    record(repo, "01.2", "opus", "high", 0, "100", "2.00")
    result = bc(repo, "spend", PHASE)
    assert result.stdout.strip() == "4.25"


def preexisting_edits_left_alone(repo, tmp_path, monkeypatch):
    (repo / "src/other.txt").write_text("mine\n")
    bc(repo, "start", PHASE)
    build_a(repo)
    assert record(repo, "01.1").returncode == 0
    assert bc(repo, "commit", PHASE, "01.1").returncode == 0
    assert "src/other.txt" not in changed(repo)
    assert " M src/other.txt" in git(repo, "status", "--porcelain")


def invalid_json_refused(repo, tmp_path, monkeypatch):
    bad = stage_file(repo, "01.1")
    del bad["brief"]["checks"]
    write_json(repo / PHASE / "01.1.json", bad)
    result = bc(repo, "start", PHASE, strict=False)
    assert result.returncode == 1
    assert "checks" in result.stdout
    assert json.loads((repo / PHASE / "phase.json").read_text())["record"] == {}

    write_json(repo / PHASE / "01.1.json", STAGES["01.1"])
    assert bc(repo, "start", PHASE).returncode == 0
    head = git(repo, "rev-parse", "HEAD")
    review = {"findings": [{"type": "style", "severity": "blocking", "stage": "01.1", "file": "src/a.txt",
                            "line": 1, "evidence": "x", "action": "fix", "fix_paths": [],
                            "removes": []}], "verdict": "not-ready"}
    write_json(repo / PHASE / "review.json", review)
    result = bc(repo, "finish", PHASE)
    assert result.returncode == 1
    assert "type" in result.stdout
    assert git(repo, "rev-parse", "HEAD") == head


def finish_phase(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    build_a(repo)
    record(repo, "01.1")
    bc(repo, "commit", PHASE, "01.1")
    write_json(repo / PHASE / "review.json", REVIEW)
    assert bc(repo, "finish", PHASE).returncode == 1  # 01.2 has no commit
    (repo / "src/b.txt").write_text("b2\n")
    record(repo, "01.2", "haiku", "high")
    bc(repo, "commit", PHASE, "01.2")
    stage_commit = git(repo, "rev-parse", "--short", "HEAD").strip()
    result = bc(repo, "finish", PHASE)
    assert result.returncode == 0, result.stdout + result.stderr
    text = phase_md(repo)
    assert f"Status: built {stage_commit}" in text
    assert "| 01.1 | Write a | coding:0,comprehension:0,context:0,thinking:0 | first | done |" in text and \
        "| 01.2 | Write b | coding:0,comprehension:0,context:0,thinking:0 | after 01.1 | done |" in text
    assert f"Phase: {PHASE}" in message(repo)
    assert set(changed(repo)) >= {PHASE_MD, f"{PHASE}/phase.json", f"{PHASE}/01.1.json", f"{PHASE}/review.json",
                                   f"{PLAN_DIR}/plan.md"}
    assert git(repo, "status", "--porcelain") == ""


def finish_reads_pass_files(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    build_a(repo)
    record(repo, "01.1")
    bc(repo, "commit", PHASE, "01.1")
    (repo / "src/b.txt").write_text("b2\n")
    record(repo, "01.2", "haiku", "high")
    bc(repo, "commit", PHASE, "01.2")
    structure = {"type": "structure", "kind": "limit", "level": "high", "severity": "should-fix", "stage": "01.1",
                 "file": "src/a.txt", "line": 1, "evidence": "statements 40 of 25", "action": "fix",
                 "fix_paths": ["src/a.txt"], "removes": []}
    write_json(repo / PHASE / "review.json", REVIEW)
    write_json(repo / PHASE / "review-structure-r2.json", {"findings": [structure], "verdict": "not-ready"})
    result = bc(repo, "finish", PHASE)
    assert result.returncode == 1
    assert "review-structure-r2.json" in result.stdout and "severity blocking" in result.stdout

    write_json(repo / PHASE / "review-structure-r2.json",
               {"findings": [{**structure, "severity": "blocking"}], "verdict": "not-ready"})
    result = bc(repo, "finish", PHASE)
    assert result.returncode == 0, result.stdout + result.stderr
    assert {f"{PHASE}/review.json", f"{PHASE}/review-structure-r2.json"} <= set(changed(repo))


def fix_commit(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    build_a(repo)
    record(repo, "01.1")
    bc(repo, "commit", PHASE, "01.1")
    (repo / "src/a.txt").write_text("a3\n")
    assert record(repo, "01.1", "sonnet", "medium", 0, "300", "0.05", "--fix").returncode == 0
    assert bc(repo, "commit", PHASE, "01.1").returncode == 0
    msg = message(repo)
    assert "Fixes-Stage: 01.1" in msg and "Stage: 01.1\n" not in msg.replace("Fixes-Stage", "")
    assert "| opus | high | claude-code | 1 | 1/1 | 0/1 | 0 | 1 |" in stats(repo)
    # a raised revision reopens the stage; its rebuild is a fix, with a changed file and then with none
    for revision, content in ((2, "a4\n"), (3, None)):
        edit_brief(repo, "01.1", revision=revision, goal=f"Write a, revision {revision}")
        if content:
            (repo / "src/a.txt").write_text(content)
        assert record(repo, "01.1", "sonnet", "medium", 0, "300", "0.05", "--fix").returncode == 0
        assert bc(repo, "commit", PHASE, "01.1").returncode == 0
        assert "Fixes-Stage: 01.1" in message(repo)
        assert changed(repo) == (["src/a.txt"] if content else [])
        assert f"| 01.1 | Write a, revision {revision} | coding:0,comprehension:0,context:0,thinking:0 | first | done |" in phase_md(repo)


def fix_may_change_tests(repo, tmp_path, monkeypatch):
    assert is_test("src/foo_test.go") and is_test("conftest.py")
    bc(repo, "start", PHASE)
    build_a(repo)
    (repo / "tests").mkdir()
    (repo / "tests/test_x.py").write_text("x\n")
    first = record(repo, "01.1")  # a build stays limited
    assert (first.returncode, json.loads(first.stdout)["outside"]) == (1, ["tests/test_x.py"])
    (repo / "tests/test_x.py").unlink()
    assert record(repo, "01.1").returncode == 0
    bc(repo, "commit", PHASE, "01.1")
    (repo / "src/a.txt").write_text("a3\n")
    (repo / "tests/test_x.py").write_text("x\n")
    (repo / "src/foo_test.go").write_text("package src\n")
    tests = ["src/foo_test.go", "tests/test_x.py"]
    fix = ("sonnet", "medium", 0, "300", "0.05", "--fix")
    alone = record(repo, "01.1", *fix)
    outside = json.loads(alone.stdout)["outside"]
    assert (alone.returncode, sorted(outside)) == (1, tests)
    assert f"changed files outside the stage: {', '.join(outside)}" == stage_file(repo, "01.1")["record"]["attempts"][-1]["why"]
    named = [x for p in tests for x in ("--fix-test", p)]
    no_fix = record(repo, "01.1", *fix[:-1], *named)
    assert no_fix.returncode == 2 and "--fix-test is valid only with --fix" in no_fix.stderr
    assert record(repo, "01.1", *fix, "--fix-tests").returncode == 2  # retired
    assert record(repo, "01.1", *fix, *named).returncode == 0
    attempts = stage_file(repo, "01.1")["record"]["attempts"]
    assert [sorted(x["tests_outside"]) for x in attempts] == [[], [], [], tests]
    assert bc(repo, "commit", PHASE, "01.1").returncode == 0
    assert sorted(changed(repo)) == ["src/a.txt", *tests]


def rename_from_outside_fails(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    (repo / "src/a.txt").write_text("a2\n")
    git(repo, "mv", "src/other.txt", "src/done.txt")  # into a stage file
    result = record(repo, "01.1")
    assert result.returncode == 1
    assert "src/other.txt" in json.loads(result.stdout)["outside"]


def reject_budget_stop_then_retry(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    (repo / "src/other.txt").write_text("stray\n")
    stopped = record(repo, "01.1", "haiku", "high", 8, "400", "0.25")
    assert stopped.returncode == 3
    assert json.loads(stopped.stdout)["outside"] == ["src/other.txt"]
    git(repo, "checkout", "src/other.txt")
    build_a(repo)
    assert record(repo, "01.1", "sonnet", "high").returncode == 0
    assert bc(repo, "reject", PHASE, "01.1", "tests check nothing\nsee diff").returncode == 0
    assert bc(repo, "commit", PHASE, "01.1").returncode == 1
    assert record(repo, "01.1", "opus", "high").returncode == 0
    assert bc(repo, "commit", PHASE, "01.1").returncode == 0
    msg = message(repo)
    assert "Attempt: 3" in msg
    assert "Earlier-Attempt: haiku high 400 ?s budget reached" in msg
    assert "Earlier-Attempt: sonnet high 1200 ?s tests check nothing see diff" in msg
    assert "1 accepted stages" in stats(repo)


def revision_resets_ladder(repo, tmp_path, monkeypatch):
    def plan_check():
        result = subprocess.run(["python3", str(SCRIPTS / "plan-check.py"), PLAN_DIR], cwd=repo,
                                check=False, capture_output=True, text=True)
        rows = [json.loads(x) for x in result.stdout.splitlines()[:-1]]
        return result.returncode, [x["kind"] for x in rows if x["level"] == "error"]

    bc(repo, "start", PHASE)
    (repo / "src/a.txt").write_text("a2\n")
    assert record(repo, "01.1", "opus", "high").returncode == 1
    assert bc(repo, "can-try", PHASE, "01.1", "opus", "high").returncode == 1
    assert plan_check() == (0, [])
    edit_brief(repo, "01.1", goal="Write a, edited")
    assert plan_check() == (1, ["revision"])
    attempts = stage_file(repo, "01.1")["record"]["attempts"]
    assert record(repo, "01.1", "sonnet", "high").returncode == 5
    assert stage_file(repo, "01.1")["record"]["attempts"] == attempts
    edit_brief(repo, "01.1", revision=2)
    assert plan_check() == (0, [])
    assert bc(repo, "can-try", PHASE, "01.1", "opus", "high").returncode == 0


def orchestrator_needs_session_only(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    (repo / "src/b.txt").write_text("b2\n")
    refused = record(repo, "01.2", "orchestrator", "high")
    assert refused.returncode == 2 and "session_only" in refused.stderr
    assert "attempts" not in stage_file(repo, "01.2")["record"]
    edit_brief(repo, "01.2", session_only=True)
    accepted = record(repo, "01.2", "orchestrator", "high")
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert [x["model"] for x in stage_file(repo, "01.2")["record"]["attempts"]] == ["orchestrator"]


def rebuild_needs_fix(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    build_a(repo)
    record(repo, "01.1")
    bc(repo, "commit", PHASE, "01.1")
    (repo / "src/a.txt").write_text("a3\n")
    attempts = stage_file(repo, "01.1")["record"]["attempts"]
    refused = record(repo, "01.1", "sonnet", "medium")
    assert refused.returncode == 2 and "--fix" in refused.stderr
    assert stage_file(repo, "01.1")["record"]["attempts"] == attempts
    assert record(repo, "01.1", "sonnet", "medium", 0, "300", "0.05", "--fix").returncode == 0


def invalid_stage_file_after_start(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    assert bc(repo, "can-try", PHASE, "01.1", "opus", "high").returncode == 0
    broken = stage_file(repo, "01.2")
    write_json(repo / PHASE / "01.2.json", {"brief": broken["brief"]})
    result = bc(repo, "can-try", PHASE, "01.1", "opus", "high", strict=False)
    assert result.returncode == 2 and "Traceback" not in result.stderr
    assert any("record" in json.loads(x)["msg"] for x in result.stdout.splitlines())
    write_json(repo / PHASE / "01.2.json", broken)
    edit_brief(repo, "01.1", goal="Write a, edited")
    assert bc(repo, "can-try", PHASE, "01.1", "opus", "high").returncode == 5


def commit_staged_deletion(repo, tmp_path, monkeypatch):
    edit_brief(repo, "01.2", files=[{"path": "src/b.txt", "action": "delete", "role": "b", "lines": "under 30"}])
    bc(repo, "start", PHASE)
    git(repo, "rm", "-q", "src/b.txt")
    assert record(repo, "01.2", "haiku", "high").returncode == 0
    done = bc(repo, "commit", PHASE, "01.2")
    assert done.returncode == 0, done.stderr
    assert changed(repo) == ["src/b.txt"]
    assert "src/b.txt" not in git(repo, "ls-files")


def git_failure_is_usage(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    build_a(repo)
    assert record(repo, "01.1").returncode == 0
    (repo / ".git/index.lock").write_text("")
    locked = bc(repo, "commit", PHASE, "01.1")
    assert locked.returncode == 2 and "index.lock" in locked.stderr, locked.stderr


def not_a_repository_is_usage(repo, tmp_path, monkeypatch):
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    result = bc(plain, "start", PHASE, strict=False)
    assert result.returncode == 2 and "git rev-parse --show-toplevel: fatal" in result.stderr, result.stderr


def later_check(repo, check):
    """Start the phase with 01.2's check CHECK; a commit of src/a.txt with each text and trailer: their full SHAs."""
    edit_brief(repo, "01.2", checks=[check])
    git(repo, "commit", "-qam", "01.2 check")
    assert bc(repo, "start", PHASE).returncode == 0

    def commit(text, trailer):
        (repo / "src/a.txt").write_text(text)
        git(repo, "commit", "-q", "-m", "s", "-m", trailer, "src/a.txt")
        return git(repo, "rev-parse", "HEAD").strip()
    return commit


def check_broken_earlier_blocks(repo, tmp_path, monkeypatch):
    check = "grep -qx a src/a.txt"
    commit = later_check(repo, check)
    broken = commit("a2\n", "Stage: 01.1")
    for want in (broken, None):
        if want is None:  # repaired, then broken again: the latest break is blamed
            commit("a\n", "Fixes-Stage: 01.1")
            want = commit("a3\n", "Fixes-Stage: 01.1")
        result = record(repo, "01.2")
        assert result.returncode == 6, result.stdout + result.stderr
        attempt = stage_file(repo, "01.2")["record"]["attempts"][-1]
        assert (attempt["result"], attempt["blamed"]) == ("blocked", {"stage": "01.1", "commit": want})
        assert attempt["why"] == f"check {check} broken by stage 01.1 at {want[:7]}"
        assert bc(repo, "can-try", PHASE, "01.2", "opus", "high").returncode == 0


def check_failing_at_start_fails(repo, tmp_path, monkeypatch):
    commit = later_check(repo, "test -f src/missing.txt")
    commit("a2\n", "Stage: 01.1")
    result = record(repo, "01.2")
    assert result.returncode == 1, result.stdout + result.stderr
    attempt = stage_file(repo, "01.2")["record"]["attempts"][-1]
    assert attempt["result"] == "failed" and "blamed" not in attempt


SCENARIOS = [accepted_stage_commit, routed_needs_recorded, record_times, record_feedback, record_reuses_checks,
             record_reruns_stale_checks, output_speed, stats_time_column, stats_measures_and_plans, record_measures,
             record_saves_measured, outside_change_fails, failed_check_then_retry, failed_check_keeps_tail,
             can_try_refuses_repeat, premium_spend, preexisting_edits_left_alone, invalid_json_refused, finish_phase,
             finish_reads_pass_files, fix_commit, fix_may_change_tests, rename_from_outside_fails,
             reject_budget_stop_then_retry, revision_resets_ladder, orchestrator_needs_session_only, rebuild_needs_fix,
             invalid_stage_file_after_start, commit_staged_deletion,
             git_failure_is_usage, not_a_repository_is_usage, check_broken_earlier_blocks,
             check_failing_at_start_fails]


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s.__name__ for s in SCENARIOS])
def test_gate_scenarios(scenario, repo, tmp_path, monkeypatch):
    scenario(repo, tmp_path, monkeypatch)


def test_start_refuses_changed_brief(repo):
    bc(repo, "start", PHASE)
    build_a(repo)
    assert record(repo, "01.1").returncode == 0
    edit_brief(repo, "01.1", goal="Write a, edited")
    refused = bc(repo, "start", PHASE)
    assert refused.returncode == 5, refused.stdout + refused.stderr
    want = revision_problems("01.1", {**stage_file(repo, "01.1"), "file": "01-demo/01.1.json"})
    assert want and [json.loads(x) for x in refused.stdout.splitlines()] == want


def test_start_follows_head_until_a_stage_is_tried(repo):
    def start_commit():
        return json.loads((repo / PHASE / "phase.json").read_text())["record"]["start_commit"]
    bc(repo, "start", PHASE)
    (repo / "src/other.txt").write_text("fixed\n")
    git(repo, "commit", "-qam", "plugin fix")
    bc(repo, "start", PHASE)
    head = git(repo, "rev-parse", "HEAD").strip()
    assert start_commit() == head
    build_a(repo)
    assert record(repo, "01.1").returncode == 0
    git(repo, "commit", "-q", "--allow-empty", "-m", "later")
    bc(repo, "start", PHASE)
    assert start_commit() == head
