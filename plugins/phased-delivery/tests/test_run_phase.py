import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

from test_build_check import strict_problems


TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "scripts"
TABLE = TESTS / "fixtures" / "routing-table.json"
MATCHES = dict(zip(("luna", "terra", "sol", "astra", "nova"), ("Model A", "Model B", "Model C", "Model E", "Model Fable")))
PLAN_DIR = "docs/plan"
PHASE = PLAN_DIR + "/01-demo"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           # no background maintenance: its lock file vanishes while make_repo copies .git
           "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false",
           "GIT_CONFIG_KEY_1": "gc.auto", "GIT_CONFIG_VALUE_1": "0"}

# One pair only, so a stage's ladder is used up by its first failed build.
AVAILABLE = {"tool": "claude-code", "subagent_model_choice": "allowed",
             "models": [{"id": "gpt-9-sol", "efforts": ["high"], "match": "Model C"}]}

PLAN = {"format": 2, "description": "Demo", "goal": "one and two exist.", "why": "w",
        "size": {"verdict": "full", "evidence": ["two stages"]},
        "outcomes": [{"id": "O1", "title": "one", "observable": "one exists", "how_to_check": "read it",
                      "sources": [{"doc": "spec", "section": "Goals", "quote": "one and two exist"}]}],
        "decisions": [], "existing": [],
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
                  # prints a stdout line then a stderr line, so the test sees the merged output streamed in order
                  "cat src/one.txt && echo warn >&2"),
    "01.2": stage("Write two", "after 01.1", "src/two.txt"),
}

# fake claude steps
REVISED_NOTHING = {"report": "Nothing to change.\nResult: unchanged"}
BUILD_ONE = {"files": {"src/one.txt": "one\n"}, "report": "Wrote one.\nResult: done"}
BUILD_TWO = {"files": {"src/two.txt": "two\n"}, "report": "Wrote two.\nResult: done"}
FAILED_TWO = {"report": "Wrote two."}  # writes nothing, so the stage's check fails
REVIEW = {"files": {PHASE + "/review.json": json.dumps({"findings": [], "verdict": "ready"})},
          "report": "Reviewed."}


def practice(phase=PHASE, structure=(), reuse=()):
    """The structure and reuse passes' steps, with those findings."""
    return [{"files": {f"{phase}/review-{p}.json": json.dumps({"findings": list(found), "verdict": "ready"})},
             "report": "Reviewed.\nVerdict: ready"} for p, found in (("structure", structure), ("reuse", reuse))]


PRACTICE = practice()


def raise_two(revision):
    return {"brief": {PHASE + "/01.2.json": {"revision": revision}}, "report": "Revised 01.2.\nResult: revised"}


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV},
                          capture_output=True, text=True, check=True).stdout


BUILT = {}  # (plan, stages) as JSON: the repository make_repo built for them first in this session


def make_repo(tmp_path, plan, stages):
    """A git repository with one commit: PLAN with its phase 01 of STAGES and any other phase files.
    Each distinct PLAN and STAGES is built once per session and copied after that."""
    r = tmp_path / "repo"
    key = json.dumps([plan, stages], sort_keys=True)
    if key in BUILT and not r.exists():
        shutil.copytree(BUILT[key], r, symlinks=True)
        return r
    if r.exists():  # a test that put its own files in src first gets its own build
        return build_repo(r, plan, stages)
    BUILT[key] = tmp_path.parent / "built-repos" / str(len(BUILT)) / "repo"
    shutil.copytree(build_repo(r, plan, stages), BUILT[key], symlinks=True)
    return r


def build_repo(r, plan, stages):
    (r / "src").mkdir(parents=True, exist_ok=True)  # a test may put its own files in src first
    (r / PHASE).mkdir(parents=True)
    (r / "src/base.txt").write_text("base\n")
    (r / "spec.md").write_text("Goals: one and two exist.\n")
    files = {"plan.json": {**plan, "docs": {"spec": "spec.md"}}, "models-available.json": AVAILABLE, "build.json": BUILD,
             "01-demo/phase.json": PHASE_JSON, **stages}
    for name, data in files.items():
        (r / PLAN_DIR / name).parent.mkdir(exist_ok=True)
        (r / PLAN_DIR / name).write_text(json.dumps(data))
    subprocess.run([sys.executable, SCRIPTS / "select-models.py", r / PLAN_DIR / "models-available.json",
                    "--table", TABLE, "--out", r / PLAN_DIR / "models.md"], check=True, capture_output=True)
    subprocess.run([sys.executable, SCRIPTS / "plan-check.py", r / PLAN_DIR, "--repo", r], check=True,
                   capture_output=True)
    git(r, "init", "-q")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "base")
    return r


@pytest.fixture
def repo(tmp_path):
    """A plan with one phase of two stages, each creating a file."""
    return make_repo(tmp_path, PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})


def test_make_repo_cached(tmp_path, monkeypatch):
    stages = {f"01-demo/{sid}.json": s for sid, s in STAGES.items()}
    first = make_repo(tmp_path / "a", PLAN, stages)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a cached build ran a subprocess"))
    second = make_repo(tmp_path / "b", PLAN, stages)
    monkeypatch.undo()
    (first / "src/base.txt").write_text("edited\n")
    assert (second / "src/base.txt").read_text() == "base\n"
    assert git(second, "log", "--format=%s") == "base\n" and not git(second, "status", "--porcelain")


def drive(repo, steps, stall=None, phase=PHASE, task_stall=None, options=(), work=True, strict=True):
    """Run the driver on the phase with a fake claude that takes STEPS in order (a new list per run); with STRICT,
    the fixture plan's records then pass their strict schemas."""
    tmp = repo.parent
    bin_dir = tmp / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "claude"
    stub.write_text(f'#!/bin/sh\nexec sh "{TESTS / "fake-claude.sh"}" "$@"\n')
    stub.chmod(0o755)
    plan = tmp / "steps.json"
    plan.write_text(json.dumps(steps))
    Path(f"{plan}.calls").unlink(missing_ok=True)
    env = {**os.environ, **GIT_ENV, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_CLAUDE_PLAN": str(plan)}
    if stall:
        env["CLAUDE_BUILD_STALL"] = str(stall)
    if task_stall:
        env["CLAUDE_BUILD_TASK_STALL"] = str(task_stall)
    result = subprocess.run([sys.executable, SCRIPTS / "run-phase.py", phase, "--repo", repo, "--table", TABLE,
                             *(["--work", tmp / "work"] if work else []), *options], cwd=repo, env=env,
                            capture_output=True, text=True)
    assert not strict or strict_problems(repo) == [], strict_problems(repo)
    return result


def calls(repo):
    """How many times the last drive called claude."""
    path = repo.parent / "steps.json.calls"
    return len(path.read_text().splitlines()) if path.exists() else 0


def read(repo, name):
    return json.loads((repo / PHASE / name).read_text())


def halt(repo):
    found = read(repo, "phase.json")["record"].get("halt") or {}
    return found.get("reason"), found.get("stage")


def subjects(repo):
    return git(repo, "log", "--format=%s").splitlines()


def test_builds_phase(repo):
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(repo) == 6
    assert "Status: built" in (repo / PHASE / "phase.md").read_text()
    assert any(s.startswith("01.1 Write one") for s in subjects(repo))
    assert any(s.startswith("01.2 Write two") for s in subjects(repo))
    assert git(repo, "status", "--porcelain") == ""
    assert "Codex: off (driver version 1)" in result.stdout
    assert "Prepare: run" in result.stdout
    assert "[driver] prepare: an open assumption" in result.stderr.splitlines(), result.stderr
    # the live feed of each call, on stderr
    for line in ("[prepare] thinking: fake thinking", "[build-01.1] Bash: true", "result: success, $0.01"):
        assert line in result.stderr, result.stderr
    # the driver's steps and each check's command and exit, in the order they happen
    lines = result.stderr.splitlines()
    wanted = ["[driver] phase 01-demo: start", "[driver] stage 01.1: build", "[driver] stage 01.1: checks",
              "[check-01.1] $ cat src/one.txt && echo warn >&2", "[check-01.1] one", "[check-01.1] warn",
              "[check-01.1] exit 0", "[driver] stage 01.1: accepted",
              "[driver] review: start", "[driver] review round 1: 0 findings", "[driver] finish: built"]
    assert all(x in lines for x in wanted), result.stderr
    assert [lines.index(x) for x in wanted] == sorted(lines.index(x) for x in wanted), result.stderr
    assert any(x.startswith("[driver] stage 01.1: committed ") for x in lines), result.stderr
    assert "[check-01.2] $ test -f src/two.txt" in lines, result.stderr


def test_prepare_only_when_unresolved(tmp_path):
    settled = {**PHASE_JSON, "brief": {**PHASE_JSON["brief"], "assumptions": []}}
    r = three_phases(tmp_path, settled, [{"where": "src/base.txt:1", "shows": "base", "fact": "the base line"}])
    r1 = drive(r, [BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert "[driver] prepare: skipped (nothing unresolved)" in r1.stderr.splitlines(), r1.stderr
    # the cited file changed after the plan's start, its shows words moved down a line: they still resolve
    (r / "src/base.txt").write_text("changed\nbase\n")
    git(r, "commit", "-q", "-am", "change base")
    r2 = drive(r, phase_steps("02-more", "src/three.txt")[1:], phase=PLAN_DIR + "/02-more")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert calls(r) == 4
    assert "[driver] prepare: skipped (nothing unresolved)" in r2.stderr.splitlines(), r2.stderr
    assert "Prepare: skipped (nothing unresolved)" in r2.stdout
    # the shows words are gone, so phase 03's citation is found nowhere and prepare runs
    (r / "src/base.txt").write_text("changed\n")
    git(r, "commit", "-q", "-am", "lose base")
    r3 = drive(r, [REVISED_NOTHING], phase=PLAN_DIR + "/03-docs", strict=False)
    assert "[driver] prepare: plan-check failed" in r3.stderr.splitlines(), r3.stderr
    assert calls(r) == 1



def test_logs_kept_in_plan(repo):
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE], work=False)
    assert result.returncode == 0, result.stdout + result.stderr
    [folder] = (repo / PLAN_DIR / "runs" / "01-demo").iterdir()
    assert folder.name in result.stderr.splitlines()[0]
    assert (folder / "feed.log").is_file()
    assert {"build-01.1", "build-01.2", "review"} <= {p.name[3:] for p in folder.iterdir() if p.is_dir()}
    assert git(repo, "status", "--porcelain", "--untracked-files=all") == ""
    assert "Status: built" in (repo / PHASE / "phase.md").read_text()


def test_report_time_by_step(repo):
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    time_line = lines[lines.index("Codex: off (driver version 1)") + 1]
    assert time_line.startswith("Time: "), result.stdout
    for step in ("builds", "checks", "prepare", "review"):
        assert re.search(rf"\b{step} \d+m \d+s", time_line), time_line
    assert "unknown" not in time_line
    # six calls, each 5 output tokens in 2 s of API time
    assert time_line.endswith(", model 0m 12s at 2 output tokens/s"), time_line
    entries = [x for sid in ("01.1", "01.2") for x in read(repo, f"{sid}.json")["record"]["attempts"]]
    entries += read(repo, "phase.json")["record"]["runs"]
    assert all(isinstance(x["seconds"], int) and x["started"].endswith("Z") for x in entries), entries
    assert all((x["output_tokens"], x["model_seconds"]) == (5, 2) for x in entries), entries


def test_report_reads(tmp_path):
    one = stage("Write one", "first", "src/one.txt", STAGES["01.1"]["brief"]["tests"])
    one["brief"]["context"]["code_read"] = [{"where": "src/base.txt:1", "shows": "base", "fact": "the base line"}]
    (tmp_path / "repo/src").mkdir(parents=True)
    (tmp_path / "repo/src/twelve.txt").write_text("".join(f"{n}\n" for n in range(1, 13)))
    repo = make_repo(tmp_path, PLAN, {"01-demo/01.1.json": one, "01-demo/01.2.json": STAGES["01.2"]})
    tools = [("Read", {"file_path": str(repo / "src/base.txt"), "offset": 1, "limit": 5}),  # inside the excerpt
             # lines 2-11 of twelve.txt; the piped cat and grep are not counted
             ("Bash", {"command": "cd src && sed -n 2,11p twelve.txt; cat twelve.txt | head -1; grep 1 twelve.txt"}),
             ("Bash", {"command": "pytest -q && FOO=1 timeout 60 python3 -m pytest -q 2>&1 | tail -1"})]
    events = [{"type": "assistant", "message": {"content": [{"type": "tool_use", "name": n, "input": i}]}}
              for n, i in tools]
    result = drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "events": events}, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    attempt = read(repo, "01.1.json")["record"]["attempts"][-1]
    assert (attempt["beyond_pack"], attempt["test_runs"]) == (10, 2), attempt
    lines = result.stdout.splitlines()
    assert lines[lines.index("Codex: off (driver version 1)") + 2] == \
        "Reads: 10 lines beyond the pack, 2 test runs in 6 calls", result.stdout


def test_driver_passes_guide_separately(repo):
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    build = json.loads((repo.parent / "steps.json.calls").read_text().splitlines()[1])
    guide = build[build.index("--append-system-prompt-file") + 1]
    assert Path(guide).name == "stage-builder.md"
    text = build[build.index("--stdin") + 1]
    assert text.startswith("\n## Inputs\n") and Path(guide).read_text() not in text
    assert "--exclude-dynamic-system-prompt-sections" in build

def test_build_json_sets_trailers(repo):
    build = repo / PLAN_DIR / "build.json"
    plan_now = lambda: {p: p.read_bytes() for p in (repo / PLAN_DIR).rglob("*") if p.is_file()}
    before = plan_now()
    for text, named in [(None, "build.json"), ("{", "build.json"),
                        (json.dumps({"instructions": [], "subject_suffix": ""}), "trailers"),
                        (json.dumps({**BUILD, "subject_suffix": 1}), "subject_suffix")]:
        build.unlink(missing_ok=True)
        if text is not None:
            build.write_text(text)
        result = drive(repo, [])
        assert result.returncode == 2 and str(build) in result.stderr and named in result.stderr, result.stderr
        assert calls(repo) == 0
    build.write_text(json.dumps(BUILD))
    assert plan_now() == before
    for option in (["--instructions", "CLAUDE.md"], ["--subject-suffix", "x"], ["--extra-trailer", "X: y"]):
        result = drive(repo, [], options=option)
        assert result.returncode == 2 and "unrecognized arguments" in result.stderr, result.stderr
    build.write_text(json.dumps({"instructions": ["CLAUDE.md"], "subject_suffix": "(demo)",
                                 "trailers": ["Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"],
                                 "suite": ""}))
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    prompts = [json.loads(x) for x in (repo.parent / "steps.json.calls").read_text().splitlines()]
    assert all(f"- Project instructions: `{repo / 'CLAUDE.md'}`" in x[x.index("--stdin") + 1] for x in prompts)
    stages = [s for s in git(repo, "log", "--format=%s%n%b%x00").split("\0") if s.strip().startswith("01.")]
    assert len(stages) == 2
    assert all(s.strip().splitlines()[0].endswith(" (demo)") for s in stages), stages
    assert all("Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" in s for s in stages), stages
    assert (repo.parent / "work" / "feed.log").read_text().endswith(result.stderr)


def test_build_json_needs_suite(repo):
    build = repo / PLAN_DIR / "build.json"
    for data, said in [({k: v for k, v in BUILD.items() if k != "suite"}, "missing key suite"),
                       ({**BUILD, "suite": ["pytest"]}, "suite must be a string")]:
        build.write_text(json.dumps(data))
        result = drive(repo, [])
        assert result.returncode == 2 and said in result.stderr, result.stderr
        assert calls(repo) == 0


def test_settings_old_and_invalid(repo):
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Status: built" in (repo / PHASE / "phase.md").read_text()
    build, registry = repo / PLAN_DIR / "build.json", repo / ".phased-delivery" / "helpers.json"
    registry.parent.mkdir()
    helper = {"name": "fmt", "rules": "Format with fmt.", "forbid": ["print\\("]}
    for path, data, named in [(build, {**BUILD, "limits": {"statements": "25"}}, "limits.statements"),
                              (build, {**BUILD, "limits": {"lines": 3}}, "limits.lines"),
                              (registry, {"limits": {"params": 0}}, "limits.params"),
                              (registry, {"helpers": [{"name": "fmt", "rules": "r"}]}, "helpers[0].forbid"),
                              (build, {**BUILD, "helpers": [{**helper, "name": ""}]}, "helpers[0].name"),
                              (registry, {"helpers": [helper, {**helper, "forbid": ["("]}]}, "helpers[1].forbid")]:
        path.write_text(json.dumps(data))
        result = drive(repo, [])
        assert result.returncode == 2 and str(path) in result.stderr and named in result.stderr, result.stderr
        assert calls(repo) == 0
        build.write_text(json.dumps(BUILD))
        registry.unlink(missing_ok=True)


def test_gate_reuses_builder_checks(repo):
    checked = {**BUILD_ONE, "run": [f"python3 {SCRIPTS / 'build-check.py'} checks {repo / PHASE} 01.1"]}
    result = drive(repo, [REVISED_NOTHING, checked, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    [attempt] = read(repo, "01.1.json")["record"]["attempts"]
    assert attempt["result"] == "accepted" and attempt["checks_reused"] and attempt["check_seconds"] == 0, attempt
    lines = result.stderr.splitlines()
    assert "[check-01.1] reused $ cat src/one.txt && echo warn >&2" in lines, result.stderr
    assert "[check-01.1] exit 0" not in lines, result.stderr
    # 01.2's builder ran no checks, so its gate runs them
    assert "[check-01.2] reused" not in result.stderr and "[check-01.2] $ test -f src/two.txt" in lines


def set_suite(repo, suite):
    (repo / PLAN_DIR / "build.json").write_text(json.dumps({**BUILD, "suite": suite}))
    git(repo, "commit", "-q", "-am", "suite")


def review_inputs(repo):
    [folder] = [p for p in (repo.parent / "work").iterdir() if p.name.endswith("-review")]
    return (folder / "inputs.md").read_text()


def test_phase_suite_before_review(tmp_path):
    # 01.2's own check may not be the suite, which plan-check refuses
    two = stage("Write two", "after 01.1", "src/two.txt", check="cat src/two.txt")
    repo = make_repo(tmp_path, PLAN, {"01-demo/01.1.json": STAGES["01.1"], "01-demo/01.2.json": two})
    set_suite(repo, "test -f src/two.txt")
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stderr.splitlines()
    assert lines.count("[suite] $ test -f src/two.txt") == 1, result.stderr
    built = next(i for i, x in enumerate(lines) if x.startswith("[driver] stage 01.2: committed "))
    reviewed = next(i for i, x in enumerate(lines) if x.startswith("[review] "))
    assert built < lines.index("[suite] $ test -f src/two.txt") < lines.index("[suite] exit 0") < reviewed
    [entry] = read(repo, "phase.json")["record"]["suite"]
    assert entry["when"] == "review" and entry["exit"] == 0 and isinstance(entry["seconds"], int)
    assert re.search(r"^- Suite: passed in \d+s$", review_inputs(repo), re.MULTILINE), review_inputs(repo)
    time_line = next(x for x in result.stdout.splitlines() if x.startswith("Time: "))
    assert re.search(r"\bsuite \d+m \d+s", time_line), time_line


def test_review_reuses_passing_suite(tmp_path):
    def halted_review(folder, suite):
        two = stage("Write two", "after 01.1", "src/two.txt", check="cat src/two.txt")
        repo = make_repo(folder, PLAN, {"01-demo/01.1.json": STAGES["01.1"], "01-demo/01.2.json": two})
        set_suite(repo, f"echo ran >> ../suite.log; {suite}")  # the log sits beside the repository, outside git
        first = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, {**REVIEW, "exit": 3}])
        assert first.returncode == 10, first.stdout + first.stderr
        return repo
    # a passing run on the same commit is reused by the review after the halt
    repo = halted_review(tmp_path / "pass", "true")
    second = drive(repo, [REVIEW, *PRACTICE])
    assert second.returncode == 0, second.stdout + second.stderr
    assert "[driver] suite: reused" in second.stderr
    assert (repo.parent / "suite.log").read_text() == "ran\n"
    assert [x["when"] for x in read(repo, "phase.json")["record"]["suite"]] == ["review"]
    # a failed run is not reused: the review runs the suite again
    repo = halted_review(tmp_path / "fail", "false")
    second = drive(repo, [REVIEW, *PRACTICE])
    assert "[driver] suite: reused" not in second.stderr
    assert halt(repo) == ("suite-failed", None)
    assert [(x["when"], x["exit"]) for x in read(repo, "phase.json")["record"]["suite"]] == [
        ("review", 1), ("review", 1), ("fixes", 1)]


def test_suite_failing_after_fixes_halts(repo):
    set_suite(repo, "echo missing three; test -f src/three.txt")
    finding = {"type": "bug", "severity": "blocking", "stage": "01.1", "file": "src/one.txt",
               "line": 1, "evidence": "e", "action": "fix", "size": "stage"}
    review = {"files": {PHASE + "/review.json": json.dumps({"findings": [finding], "verdict": "not-ready"})},
              "report": "Reviewed."}
    fixed = {"files": {"src/one.txt": "one, fixed\n"}, "report": "Fixed.\nResult: done"}
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, review, *PRACTICE, fixed])
    assert result.returncode == 10, result.stdout + result.stderr
    assert halt(repo) == ("suite-failed", None)
    record = read(repo, "phase.json")["record"]
    assert record["halt"]["step"] == "review" and "missing three" in record["halt"]["detail"]
    assert [(x["when"], x["exit"]) for x in record["suite"]] == [("review", 1), ("fixes", 1)]
    assert "- Suite: failed, exit 1" in review_inputs(repo)
    assert (repo / "src/one.txt").read_text() == "one, fixed\n"


def test_feed_reaches_stderr(repo):
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    work = repo.parent / "work"
    lines = result.stderr.splitlines()
    assert lines[0] == f"[driver] work: {work}"
    assert (work / "feed.log").read_text() == result.stderr
    # each call's feed comes between the driver's lines around it, as it happens
    wanted = ["[driver] stage 01.1: build", "[build-01.1] thinking: fake thinking", "[build-01.1] Bash: true",
              "[driver] stage 01.1: checks", "[driver] stage 01.1: accepted"]
    assert all(x in lines for x in wanted), result.stderr
    assert [lines.index(x) for x in wanted] == sorted(lines.index(x) for x in wanted), result.stderr


def test_self_hosted_runs_repo_snapshot(tmp_path):
    # the fixture repo tracks a copy of this plugin whose run-phase.py marks its start line
    plugin = tmp_path / "repo" / "tools" / "phased-delivery"
    for part in ("scripts", "skills", ".claude-plugin"):
        shutil.copytree(TESTS.parent / part, plugin / part, ignore=shutil.ignore_patterns("__pycache__"))
    driver = plugin / "scripts" / "run-phase.py"
    start = 'say(f"phase {os.path.basename(pdir)}: start")'
    assert start in driver.read_text()
    driver.write_text(driver.read_text().replace(start, 'say(f"phase {os.path.basename(pdir)}: start (snapshot)")'))
    repo = make_repo(tmp_path, PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})
    short = git(repo, "rev-parse", "--short", "HEAD").strip()
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stderr.splitlines()
    assert lines[:2] == [f"[driver] work: {repo.parent / 'work'}", f"[driver] plugin: repo at {short}"], result.stderr
    assert sum("plugin: repo at" in x for x in lines) == 1, result.stderr
    assert "[driver] phase 01-demo: start (snapshot)" in lines, result.stderr
    assert (repo / PLAN_DIR / "runs" / "01-demo" / f"plugin-{short}" / "scripts" / "run-phase.py").is_file()
    assert read(repo, "phase.json")["record"].get("built")
    assert not git(repo, "status", "--porcelain")


def test_builds_in_order(tmp_path):
    # 01.3 is numbered after the integration stage 01.2 but ordered before it; make_repo runs plan-check.py
    def kinded(s, kind, **brief):
        return {**s, "brief": {**s["brief"], "kind": kind, **brief}}
    plan = {**PLAN, "phases": [{**PLAN["phases"][0], "kind": "work"},
                               {"phase": "02", "dir": "02-docs", "name": "docs", "kind": "docs",
                                "depends_on": ["01"]}]}
    r = make_repo(tmp_path, plan, {
        "01-demo/01.1.json": kinded(STAGES["01.1"], "skeleton+interfaces"),
        "01-demo/01.2.json": kinded(STAGES["01.2"], "integration", order="after 01.3"),
        "01-demo/01.3.json": kinded(stage("Write three", "after 01.1", "src/three.txt"), "internals"),
        "02-docs/phase.json": PHASE_JSON,
        "02-docs/02.1.json": stage("Write docs", "after 01.2", "docs.md")})
    build_three = {"files": {"src/three.txt": "three\n"}, "report": "Wrote three.\nResult: done"}
    result = drive(r, [REVISED_NOTHING, BUILD_ONE, build_three, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    assert [s[:4] for s in subjects(r) if s.startswith("01.")] == ["01.2", "01.3", "01.1"]  # newest first


def test_plan_ignored_by_git(repo):
    # a plan kept out of the repository: stages are committed, the plan directory never is
    (repo / ".gitignore").write_text(PLAN_DIR + "/\n")
    git(repo, "rm", "-r", "-q", "--cached", PLAN_DIR)
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "ignore the plan")
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Status: built" in (repo / PHASE / "phase.md").read_text()
    assert [s[:4] for s in subjects(repo)[:2]] == ["01.2", "01.1"]
    assert git(repo, "ls-files", PLAN_DIR) == ""
    assert git(repo, "status", "--porcelain") == ""


def test_plan_outside_repo(repo):
    # a plan folder outside --repo: stages are committed, the plan folder is left alone
    outside = repo.parent / "plan"
    (repo / PLAN_DIR).rename(outside)
    git(repo, "commit", "-q", "-am", "move the plan out")
    review = {**REVIEW, "files": {str(outside / "01-demo/review.json"): REVIEW["files"][PHASE + "/review.json"]}}
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, review, *practice(outside / "01-demo")],
                   phase=outside / "01-demo")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Status: built" in (outside / "01-demo/phase.md").read_text()
    assert [s[:4] for s in subjects(repo)[:2]] == ["01.2", "01.1"]
    assert git(repo, "status", "--porcelain") == ""


def five_models(repo, basis=None):
    """REPO offering five models of five efforts, with 01.2's model_basis set to BASIS when given."""
    plan = repo / PLAN_DIR
    (plan / "models-available.json").write_text(json.dumps({**AVAILABLE, "models": [
        {"id": f"gpt-9-{name}", "efforts": ["low", "medium", "high", "xhigh", "max"], "match": MATCHES[name]}
        for name in ("luna", "terra", "sol", "astra", "nova")]}))
    if basis:
        two = json.loads((plan / "01-demo/01.2.json").read_text())
        two["brief"]["model_basis"] = basis
        (plan / "01-demo/01.2.json").write_text(json.dumps(two))
    for cmd in ([SCRIPTS / "select-models.py", plan / "models-available.json", "--table", TABLE,
                 "--out", plan / "models.md"], [SCRIPTS / "plan-check.py", plan, "--repo", repo]):
        subprocess.run([sys.executable, *cmd], check=True, capture_output=True)
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "five models")


def made_pairs(repo):
    """The (model, effort) of each claude call of the last drive."""
    made = [json.loads(x) for x in (repo.parent / "steps.json.calls").read_text().splitlines()]
    return [(x[x.index("--model") + 1], x[x.index("--effort") + 1]) for x in made]


TOP_BASIS = dict(zip("JRCKPVS", (2, 1, 1, 2, 2, 2, 2)))  # coding 2 with two thinking items: its phase review is top


# the top review may take Fable: the fresh week has room for this phase
@pytest.mark.parametrize("basis, pair", [(None, None), (TOP_BASIS, ("gpt-9-nova", "medium"))])
def test_review_routed_by_hardest_stage(repo, basis, pair):
    five_models(repo, basis)
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    assert made_pairs(repo)[3] == (pair or review_pair(repo, "review"))


def test_routes_by_load(repo):
    five_models(repo)
    finding = {"type": "unneeded-code", "severity": "should-fix", "stage": "01.1", "file": "src/one.txt",
               "line": 1, "evidence": "e" * 90000, "action": "remove", "size": "local"}
    second = {**finding, "line": 2, "evidence": "e"}
    review = {"files": {PHASE + "/review.json": json.dumps({"findings": [finding, second], "verdict": "ready"})},
              "report": "Reviewed."}
    fixed = {"files": {"src/one.txt": "one, fixed\n"}, "report": "Fixed.\nResult: done"}
    # the first fix changes nothing and is undone; the second, one step up, makes the fix; the long evidence puts
    # the fix prompt over the context threshold, so the fix routes off the build's pair
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, review, *PRACTICE, {"report": "Result: done"}, fixed])
    assert result.returncode == 0, result.stdout + result.stderr
    pairs = made_pairs(repo)
    assert pairs[0] == review_pair(repo, "review") and pairs[3] == review_pair(repo, "review")
    assert pairs[4] == pairs[5] == review_pair(repo, "pass")
    assert pairs[1] != pairs[6] != pairs[7]
    assert "again one step up" in result.stderr
    built, *fixes = [x["routed"] for x in read(repo, "01.1.json")["record"]["attempts"]]
    assert built["needs"] == dict(coding=0, comprehension=0, context=0, thinking=0)
    assert [x["needs"]["context"] for x in fixes] == [1, 1]
    # two local findings: the fix's own change lines, not the stage's planned 15
    assert built["dims"]["change_lines"] == 15 and [x["dims"]["change_lines"] for x in fixes] == [30, 30]


def review_pair(repo, role, *more):
    out = subprocess.run([sys.executable, SCRIPTS / "select-models.py", "route", repo / PLAN_DIR / "models-available.json",
                          "--table", TABLE, "--role", role, *more], check=True, capture_output=True, text=True)
    pair = json.loads(out.stdout)
    return pair["model"], pair["effort"]


def test_old_form_brief_builds(repo):
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    one = read(repo, "01.1.json")
    assert "load" not in one["brief"] and one["record"]["commit"]
    assert one["record"]["attempts"][0]["routed"]["needs"]["coding"] == 0


def test_fable_week_gates_premium(repo):
    sys.path.insert(0, str(SCRIPTS))
    import fable_week
    five_models(repo, TOP_BASIS)
    path = Path(os.environ["XDG_CONFIG_HOME"]) / "phased-delivery" / "fable-week.json"
    spent = {**fable_week.new_week(None, fable_week.START_RATES), "used": 50.0}
    fable_week.save(path, spent)
    steps = [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE]
    result = drive(repo, steps)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Fable off: week share spent" in result.stderr
    assert all(model != "gpt-9-nova" for model, _ in made_pairs(repo))
    shared = make_repo(repo.parent / "shared", PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})
    five_models(shared, TOP_BASIS)
    share = {"plan": os.path.realpath(shared / PLAN_DIR), "phase": "01-demo", "stage": "01.1",
             "model": "gpt-9-nova", "effort": "medium", "cost": 1.0, "percent": fable_week.PLAN_PERCENT}
    fable_week.save(path, {**fable_week.new_week(None, fable_week.START_RATES), "used": fable_week.PLAN_PERCENT,
                           "calls": [share]})
    result = drive(shared, steps)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Fable off: phase share spent" in result.stderr
    assert all(model != "gpt-9-nova" for model, _ in made_pairs(shared))
    fresh = make_repo(repo.parent / "allowed", PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})
    five_models(fresh, TOP_BASIS)
    # the Fable review stops at its cost cap: charged, then run once more on the standard review pick
    capped = [*steps[:3], {**REVIEW, "exit": 8}, *steps[3:]]
    result = drive(fresh, capped, options=["--allow-fable"])
    assert result.returncode == 0, result.stdout + result.stderr
    assert made_pairs(fresh)[3][0] == "gpt-9-nova" and made_pairs(fresh)[4] == review_pair(fresh, "review")
    assert "again on the standard review pick" in result.stderr
    charged = [x for x in json.loads(path.read_text())["calls"] if x["plan"] == os.path.realpath(fresh / PLAN_DIR)]
    assert charged and all(x["percent"] == pytest.approx(x["cost"] * 0.10 * 1.4) for x in charged)


def test_one_fix_call_per_stage(repo):
    findings = [{"type": "unneeded-code", "severity": "should-fix", "stage": "01.1", "file": "src/one.txt",
                 "line": 1, "evidence": f"evidence {n}", "action": "fix"} for n in ("first", "second")]
    review = {"files": {PHASE + "/review.json": json.dumps({"findings": findings, "verdict": "ready"})},
              "report": "Reviewed."}
    fixed = {"files": {"src/one.txt": "one, fixed\n"}, "report": "Fixed.\nResult: done"}
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, review, *PRACTICE, fixed])
    assert result.returncode == 0, result.stdout + result.stderr
    [folder] = [p for p in (repo.parent / "work").iterdir() if p.name.endswith("-fix-01.1")]
    inputs = (folder / "inputs.md").read_text()
    assert "evidence first" in inputs and "evidence second" in inputs
    record = json.loads((repo / PHASE / "phase.json").read_text())["record"]
    assert [x["status"] for x in record["findings"]] == ["fixed", "fixed"]


def test_fix_tests_allowed_for_bug_findings(repo, tmp_path):
    def fix_with_test(kind, base):
        finding = {"type": kind, "severity": "should-fix", "stage": "01.1", "file": "src/one.txt", "line": 1,
                   "evidence": "e", "action": "fix"}
        review = {"files": {PHASE + "/review.json": json.dumps({"findings": [finding], "verdict": "ready"})},
                  "report": "Reviewed."}
        fixed = {"files": {"src/one.txt": "one, fixed\n", "tests/test_one.py": "def test_one():\n    pass\n"},
                 "report": "Fixed.\nResult: done"}
        return drive(base, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, review, *PRACTICE, fixed])

    result = fix_with_test("bug", repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "tests/test_one.py" in git(repo, "log", "--grep=Fixes-Stage: 01.1", "--name-only", "--format=")
    assert "Fix test files:\n- 01.1: tests/test_one.py\n" in result.stdout
    other = make_repo(tmp_path / "other", PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})
    failed = fix_with_test("unneeded-code", other)
    assert halt(other)[0] == "fix-failed", failed.stdout + failed.stderr
    assert "outside: tests/test_one.py" in failed.stderr
    assert "Fix test files:\nnone\n" in failed.stdout


def test_fix_outside_moves_to_owning_stage(repo):
    # 01.1's fixer needs src/two.txt, which 01.2 owns: no step up; 01.2's fix makes the change
    finding = {"type": "bug", "severity": "should-fix", "stage": "01.1", "file": "src/one.txt", "line": 1,
               "evidence": "e", "action": "fix"}
    review = {"files": {PHASE + "/review.json": json.dumps({"findings": [finding], "verdict": "ready"})},
              "report": "Reviewed."}
    outside = {"report": "The fix belongs in two.txt.\nResult: stopped: outside src/two.txt"}
    fixed = {"files": {"src/two.txt": "two, fixed\n"}, "report": "Fixed.\nResult: done"}
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, review, *PRACTICE, outside, fixed])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "which 01.2 owns: fixing there" in result.stderr and "one step up" not in result.stderr
    assert (repo / "src/two.txt").read_text() == "two, fixed\n"
    assert "src/two.txt" in git(repo, "log", "--grep=Fixes-Stage: 01.2", "--name-only", "--format=")


def test_notes_do_not_halt(repo):
    finding = {"type": "unneeded-code", "severity": "should-fix", "stage": "01.1", "file": "src/one.txt",
               "line": 1, "evidence": "kept on purpose", "action": "note"}
    review = {"files": {PHASE + "/review.json": json.dumps({"findings": [finding], "verdict": "ready"})},
              "report": "Reviewed."}
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, review, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    record = json.loads((repo / PHASE / "phase.json").read_text())["record"]
    assert [x["status"] for x in record["findings"]] == ["noted"]
    assert "noted: note `unneeded-code` in 01.1 at src/one.txt:1: kept on purpose" in result.stdout


def practice_finding(kind_type, kind, level, **more):
    return {"type": kind_type, "severity": "should-fix", "stage": "01.1", "file": "src/one.txt", "line": 1,
            "evidence": "e", "action": "note", "kind": kind, "level": level, **more}


def test_three_review_passes(tmp_path):
    big = stage("Write big", "first", "src/big.py", [
        {"test": "src/big.py", "kind": "outcome", "action": "writes", "proves": "big exists", "outcome": "O1"}])
    big["brief"]["provides"] = [{"kind": "function", "name": "big", "shape": "()", "used_by": ["later"]}]
    repo = make_repo(tmp_path, PLAN, {"01-demo/01.1.json": big})
    built = {"files": {"src/big.py": chained("big", 30)}, "report": "Wrote big.\nResult: done"}
    high = practice_finding("structure", "limit", "high", file="src/big.py")
    result = drive(repo, [REVISED_NOTHING, built, REVIEW, *practice(structure=[high])])
    assert result.returncode == 10 and halt(repo) == ("review-invalid", None), result.stdout + result.stderr
    assert "a high finding needs severity blocking" in read(repo, "phase.json")["record"]["halt"]["detail"]
    work = tmp_path / "work"
    [structure], [reuse] = call_inputs(work, "review-structure"), call_inputs(work, "review-reuse")
    assert "- Measured:\n  - medium limit src/big.py:1 big statements 32/" in structure, structure
    assert "unreferenced src/big.py" in reuse and "unreferenced" not in structure, reuse
    assert " limit src/big.py" not in reuse
    # the session deletes the invalid file; the rerun runs that pass again, then its round 2
    (repo / PHASE / "review-structure.json").unlink()
    medium = practice_finding("structure", "limit", "medium", file="src/big.py", action="mismeasured")
    result = drive(repo, practice(structure=[medium])[:1] + [{"files": {PHASE + "/review-structure-r2.json": json.dumps(
        {"findings": [medium], "verdict": "ready"})}, "report": "Reviewed.\nVerdict: ready"}])
    assert result.returncode == 0, result.stdout + result.stderr
    assert all((repo / PHASE / n).exists() for n in ("review.json", "review-structure.json", "review-reuse.json"))
    assert read(repo, "phase.json")["record"]["findings"] == [
        {"index": 0, "status": "mismeasured", "pass": "structure", "round": 1},
        {"index": 0, "status": "mismeasured", "pass": "structure", "round": 2}]


def test_review_rounds_bounded(repo):
    local = practice_finding("reuse", "duplicate", "low", action="fix", size="local")
    no_stage = practice_finding("reuse", "duplicate", "low", action="fix", size="local", stage="phase",
                                evidence="no brief")
    wide = practice_finding("reuse", "duplicate", "low", action="fix", size="stage", evidence="all over")
    one = {**BUILD_ONE, "report": "Wrote one.\nReuse: one: searched one; considered none found\nResult: done"}
    fixed = {"files": {"src/one.txt": "one, fixed\n"}, "report": "Fixed.\nResult: done"}
    second = {"files": {PHASE + "/review-reuse-r2.json": json.dumps({"findings": [wide], "verdict": "ready"})},
              "report": "Reviewed.\nVerdict: ready"}
    result = drive(repo, [REVISED_NOTHING, one, BUILD_TWO, REVIEW, *practice(reuse=[local, no_stage]), fixed, second])
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(repo) == 8  # no structure round 2, no round 3
    work = repo.parent / "work"
    assert not call_inputs(work, "review-structure-r2")
    [first], [again] = call_inputs(work, "review-reuse"), call_inputs(work, "review-reuse-r2")
    assert "- Reuse lines:\n  - Reuse: one: searched one; considered none found\n" in first, first
    start = read(repo, "phase.json")["record"]["start_commit"]
    assert "- Round: 2\n" in again and f"git diff --function-context {start}`" in again, again
    assert read(repo, "phase.json")["record"]["findings"] == [
        {"index": 0, "status": "fixed", "pass": "reuse", "round": 1},
        {"index": 1, "status": "noted", "pass": "reuse", "round": 1},
        {"index": 0, "status": "noted", "pass": "reuse", "round": 2}]
    assert "noted: fix `reuse` in 01.1 at src/one.txt:1: all over" in result.stdout
    assert "noted: fix `reuse` in phase at src/one.txt:1: no brief" in result.stdout


def chained(name, n):
    """Python source of function NAME with N + 2 statements, each assignment read by the next and each line a
    distinct call, so no run of lines is a duplicate."""
    return f"def {name}():\n    v0 = 1\n" + "".join(f"    v{k} = {name}{k}(v{k - 1})\n" for k in range(1, n + 1)) \
        + f"    return v{n}\n"


def test_driver_rules_measured(tmp_path):
    (tmp_path / "repo/src").mkdir(parents=True)
    (tmp_path / "repo/src/old.py").write_text(chained("old", 18))
    one = stage("Write big", "first", "src/big.py", [
        {"test": "src/big.py", "kind": "outcome", "action": "writes", "proves": "big exists", "outcome": "O1"}])
    one["brief"]["files"].append({"path": "src/old.py", "action": "edit", "role": "the file", "lines": "under 30"})
    one["brief"]["provides"] = [{"kind": "function", "name": n, "shape": "()", "used_by": ["later"]}
                                for n in ("big", "old")]
    repo = make_repo(tmp_path, PLAN, {"01-demo/01.1.json": one})
    built = {"files": {"src/big.py": chained("big", 30), "src/old.py": chained("old", 25)},
             "report": "Wrote big.\nResult: done"}
    fixed = {"files": {"src/old.py": chained("old", 18)}, "report": "Fixed.\nResult: done"}
    wrong = practice_finding("structure", "limit", "medium", file="src/big.py", action="mismeasured")
    again = {"files": {PHASE + "/review-structure-r2.json": json.dumps({"findings": [wrong], "verdict": "ready"})},
             "report": "Reviewed.\nVerdict: ready"}
    result = drive(repo, [REVISED_NOTHING, built, REVIEW, *practice(), fixed, again])
    assert result.returncode == 0, result.stdout + result.stderr
    first = [(f["file"], f["kind"], f["level"], f["action"], f["by"], f["stage"])
             for f in read(repo, "review-structure.json")["findings"]]
    assert first == [("src/big.py", "limit", "medium", "fix", "driver", "01.1"),
                     ("src/old.py", "limit", "low", "fix", "driver", "01.1")], first
    assert read(repo, "review-reuse.json")["findings"] == []  # both unreferenced functions are provided
    # round 2: the mismeasured entry drops the big one, and the fix shortened the old one
    assert read(repo, "review-structure-r2.json")["findings"] == [wrong]
    assert read(repo, "phase.json")["record"]["findings"] == [
        {"index": 0, "status": "fixed", "pass": "structure", "round": 1},
        {"index": 1, "status": "fixed", "pass": "structure", "round": 1},
        {"index": 0, "status": "mismeasured", "pass": "structure", "round": 2}]


def code_stage(order, name):
    """A middle stage writing src/NAME.py, which provides the function NAME."""
    s = stage(f"Write {name}", order, f"src/{name}.py", [
        {"test": f"src/{name}.py", "kind": "outcome", "action": "writes", "proves": f"{name} exists", "outcome": "O1"}])
    s["brief"]["provides"] = [{"kind": "function", "name": name, "shape": "()", "used_by": ["later"]}]
    s["brief"]["model_basis"]["J"] = 1
    return s


def many_pairs(base, stages, **build):
    """A repository of STAGES with five models of five efforts, so ladders have steps, and BUILD in build.json."""
    repo = make_repo(base, PLAN, {f"01-demo/{sid}.json": s for sid, s in stages.items()})
    plan = repo / PLAN_DIR
    efforts = ["low", "medium", "high", "xhigh", "max"]
    (plan / "models-available.json").write_text(json.dumps({**AVAILABLE, "models": [
        {"id": f"gpt-9-{name}", "efforts": efforts, "match": MATCHES[name]} for name in ("luna", "terra", "sol", "astra", "nova")]}))
    (plan / "build.json").write_text(json.dumps({**BUILD, **build}))
    for cmd in ([SCRIPTS / "select-models.py", plan / "models-available.json", "--table", TABLE,
                 "--out", plan / "models.md"], [SCRIPTS / "plan-check.py", plan, "--repo", repo]):
        subprocess.run([sys.executable, *cmd], check=True, capture_output=True)
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "more pairs")
    return repo


def written(name, source, result="done"):
    return {"files": {f"src/{name}.py": source}, "report": f"Wrote {name}.\nResult: {result}"}


def raise_one(revision):
    return {"brief": {PHASE + "/01.1.json": {"revision": revision}}, "report": "Revised 01.1.\nResult: revised"}


def test_measured_failure_routing(tmp_path):
    helper = {"name": "say", "rules": "Report through say.", "forbid": ["print\\("]}
    repo = many_pairs(tmp_path / "ladder", {"01.1": code_stage("first", "fmt"), "01.2": code_stage("after 01.1", "big")},
                      helpers=[helper])
    big = written("big", chained("big", 40))  # 42 statements: high over 25
    steps = [REVISED_NOTHING, written("fmt", "def fmt():\n    print(1)\n"), written("fmt", "def fmt():\n    return 1\n"),
             big, big, REVISED_NOTHING]
    result = drive(repo, steps)
    assert result.returncode == 10, result.stdout + result.stderr
    assert calls(repo) == len(steps)
    assert halt(repo) == ("practice-unresolved", "01.2")
    # forbidden: up the ladder, the next build shown the findings
    one = read(repo, "01.1.json")["record"]["attempts"]
    assert [(x["result"], x["why"]) for x in one] == [("failed", "measured"), ("accepted", "")]
    assert (one[0]["model"], one[0]["effort"]) != (one[1]["model"], one[1]["effort"])
    first, second = call_inputs(tmp_path / "ladder/work", "build-01.1")
    assert "Previous attempt measured" not in first
    assert "- Previous attempt measured:\n  - high forbidden src/fmt.py:2 say forbid" in second, second
    # statements: a second failure goes to the reviser with the practice problem
    assert [x["result"] for x in read(repo, "01.2.json")["record"]["attempts"]] == ["failed", "failed"]
    [problem] = call_inputs(tmp_path / "ladder/work", "revise")
    assert "- Problem: practice: stage 01.2\n  - high limit src/big.py:1 big statements 42/25: " in problem, problem
    assert "; base: new code\nCauses to check: " in problem
    assert "stage 01.2: the reviser changed nothing" in read(repo, "phase.json")["record"]["halt"]["detail"]

    # one pair: a used-up ladder goes to the reviser; a stopped builder with findings takes the practice route
    repo = make_repo(tmp_path / "one", PLAN, {"01-demo/01.1.json": code_stage("first", "big")})
    steps = [REVISED_NOTHING, big, raise_one(2), written("big", chained("big", 40), "stopped: too long"),
             REVISED_NOTHING]
    result = drive(repo, steps)
    assert result.returncode == 10, result.stdout + result.stderr
    assert calls(repo) == len(steps)
    assert halt(repo) == ("practice-unresolved", "01.1")
    problems = call_inputs(tmp_path / "one/work", "revise")
    assert [p.count("- Problem: practice: stage 01.1\n") for p in problems] == [1, 1]
    assert "- Previous attempt measured:" in call_inputs(tmp_path / "one/work", "build-01.1")[1]


def revise_pairs(repo):
    return [(x["model"], x["effort"]) for x in read(repo, "phase.json")["record"]["runs"] if x["stage"] == "revise"]


def test_top_plus_rationed(tmp_path):
    big = written("big", chained("big", 40))
    steps = [REVISED_NOTHING, big, big, raise_one(2), big, big, REVISED_NOTHING]
    pairs = []
    for name, build in (("on", {}), ("off", {"premium_reviser": False})):
        repo = many_pairs(tmp_path / name, {"01.1": code_stage("first", "big")}, **build)
        result = drive(repo, steps)
        assert result.returncode == 10, result.stdout + result.stderr
        assert halt(repo) == ("practice-unresolved", "01.1")
        pairs.append(revise_pairs(repo))
    top, top_plus = review_pair(repo, "review"), review_pair(repo, "top", "--premium-cap-usd", "inf")
    assert top != top_plus
    assert pairs == [[top, top_plus], [top, top]]
    # the premium reviser's revise is charged to the Fable week
    week = json.loads((Path(os.environ["XDG_CONFIG_HOME"]) / "phased-delivery" / "fable-week.json").read_text())
    assert [(x["stage"], x["model"], x["effort"]) for x in week["calls"]] == [("revise", *top_plus)]


def test_failed_practice_fix_routing(repo, tmp_path):
    high = practice_finding("structure", "limit", "high", severity="blocking", action="fix")
    raised = practice(structure=[high])[0]
    failed_fix = {"report": "Tried.\nResult: stopped: cannot"}
    done = {**raised, "files": {PHASE + "/review-structure-r2.json": json.dumps({"findings": [], "verdict": "ready"})}}
    # each fixer stops once: no try one step up
    steps = [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *practice(structure=[high]), failed_fix,
             raise_one(2), BUILD_ONE, raised, failed_fix, done]
    result = drive(repo, steps)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(repo) == len(steps)
    # O12: the failed fix goes to the reviser with the finding, not to a fix-failed halt
    [problem] = call_inputs(tmp_path / "work", "revise")
    assert ("- Problem: practice: stage 01.1\n  - the fixer of 01.1 stopped: cannot\n  - high limit src/one.txt:1: e\n"
            "Causes to check: ") in problem, problem
    assert "one step up" not in result.stderr
    # the restart shelved only the structure pass; its rerun's failed fix is noted, with no second revision
    assert all((repo / PHASE / n).exists() for n in ("review.json", "review-reuse.json", "review-structure-1.json"))
    assert not (repo / PHASE / "review-reuse-1.json").exists()
    rec = read(repo, "phase.json")["record"]
    assert rec["review_restarts"] == 1
    assert {"index": 0, "status": "noted", "pass": "structure", "round": 1} in rec["findings"]

    # a bug fix that fails measured is routed by the measured kind
    code = make_repo(tmp_path / "bug", PLAN, {"01-demo/01.1.json": code_stage("first", "big")})
    bug = {"type": "bug", "severity": "blocking", "stage": "01.1", "file": "src/big.py", "line": 1, "evidence": "e",
           "action": "fix", "size": "stage"}
    review = {"files": {PHASE + "/review.json": json.dumps({"findings": [bug], "verdict": "not-ready"})},
              "report": "Reviewed."}
    steps = [REVISED_NOTHING, written("big", chained("big", 3)), review, *PRACTICE, written("big", chained("big", 40)),
             written("big", chained("big", 40)), REVISED_NOTHING]
    result = drive(code, steps)
    assert result.returncode == 10, result.stdout + result.stderr
    assert calls(code) == len(steps)
    assert halt(code) == ("practice-unresolved", "01.1")
    [problem] = call_inputs(tmp_path / "bug/work", "revise")
    assert "- Problem: practice: stage 01.1\n  - high limit src/big.py:1 big statements 42/25: " in problem, problem


def test_stopped_fix_not_retried(repo, tmp_path):
    stopped = {"report": "Tried.\nResult: stopped: the brief forbids it"}
    bug = {"type": "bug", "severity": "blocking", "stage": "01.1", "file": "src/one.txt", "line": 1, "evidence": "e",
           "action": "fix", "size": "local"}
    review = {"files": {PHASE + "/review.json": json.dumps({"findings": [bug], "verdict": "not-ready"})},
              "report": "Reviewed."}
    # round 1: the stopped fix goes to the reviser after one call
    steps = [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, review, *PRACTICE, stopped, raise_one(2), BUILD_ONE, REVIEW]
    result = drive(repo, steps)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(repo) == len(steps)
    assert "one step up" not in result.stderr
    [problem] = call_inputs(tmp_path / "work", "revise")
    assert ("  - the fixer of 01.1 stopped: the brief forbids it\n"
            "open: fix `bug` in 01.1 at src/one.txt:1: e\n") in problem, problem

    # round 2: the stopped fix halts fix-failed, which the last round notes
    other = make_repo(tmp_path / "other", PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})
    high = practice_finding("structure", "limit", "high", severity="blocking", action="fix")
    fixed = {"files": {"src/one.txt": "one, fixed\n"}, "report": "Fixed.\nResult: done"}
    again = {"files": {PHASE + "/review-structure-r2.json": json.dumps({"findings": [bug], "verdict": "not-ready"})},
             "report": "Reviewed.\nVerdict: ready"}
    steps = [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *practice(structure=[high]), fixed, again, stopped]
    result = drive(other, steps)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(other) == len(steps)
    assert "fix 01.1: failed in round 2, noted" in result.stderr
    assert "one step up" not in result.stderr


def test_stopped_step_up_fix_not_climbed(repo, tmp_path):
    high = practice_finding("structure", "pattern", "high", severity="blocking", action="fix")
    unchanged = {"report": "Fixed.\nResult: done"}
    stopped = {"report": "Tried.\nResult: stopped: cannot"}
    # the first fix changes nothing; the fixer one step up stops: the reviser gets the stop, not the ladder's lines
    steps = [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *practice(structure=[high]), unchanged, stopped,
             raise_one(2), BUILD_ONE, practice()[0]]
    result = drive(repo, steps)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(repo) == len(steps)
    assert "again one step up" in result.stderr and "up the stage's ladder" not in result.stderr
    [problem] = call_inputs(tmp_path / "work", "revise")
    assert "  - the fixer of 01.1 stopped: cannot\n  - high pattern src/one.txt:1: e\n" in problem, problem


def test_measured_plan_gap_not_fixed(tmp_path):
    big = code_stage("first", "big")
    repo = make_repo(tmp_path, PLAN, {"01-demo/01.1.json": big})
    gap = practice_finding("structure", "limit", "medium", file="src/big.py", action="plan-gap")
    again = {"files": {PHASE + "/review-structure-r2.json": json.dumps({"findings": [], "verdict": "ready"})},
             "report": "Reviewed.\nVerdict: ready"}
    # the medium limit finding re-filed as plan-gap in round 1 only, as round 2 reports local findings: no fix call
    steps = [REVISED_NOTHING, written("big", chained("big", 30)), REVIEW, *practice(structure=[gap]), again]
    result = drive(repo, steps)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(repo) == len(steps)
    assert read(repo, "review-structure.json")["findings"] == [gap]
    assert read(repo, "phase.json")["record"]["findings"] == [
        {"index": 0, "status": "noted", "pass": "structure", "round": 1}]
    assert read(repo, "review-structure-r2.json")["findings"] == []


def test_rerun_of_built_phase(repo):
    drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    head = git(repo, "rev-parse", "HEAD")
    result = drive(repo, [])
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(repo) == 0
    assert git(repo, "rev-parse", "HEAD") == head
    assert git(repo, "status", "--porcelain") == ""
    assert "Halt: none" in result.stdout


def test_revise_then_halt(repo):
    steps = [REVISED_NOTHING, BUILD_ONE, FAILED_TWO, raise_two(2), FAILED_TWO, raise_two(3), FAILED_TWO]
    result = drive(repo, steps)
    assert result.returncode == 10, result.stdout + result.stderr
    assert calls(repo) == len(steps)
    assert halt(repo) == ("revise-capped", "01.2")
    assert read(repo, "01.1.json")["record"]["commit"]
    two = read(repo, "01.2.json")
    assert two["brief"]["revision"] == 3 and not two["record"].get("commit")
    assert [x["result"] for x in two["record"]["attempts"]] == ["failed"] * 3
    assert "Halt: revise-capped at build 01.2" in result.stdout
    lines = result.stderr.splitlines()
    assert "[driver] stage 01.2: failed" in lines, result.stderr
    assert "[check-01.2] exit 1" in lines, result.stderr
    revising = next(i for i, x in enumerate(lines) if x.startswith("[driver] stage 01.2: revising: "))
    assert lines[revising + 1].startswith("[revise] "), result.stderr
    assert lines[-1] == "[driver] halted at build 01.2: revise-capped", result.stderr


def test_resume_after_halt(repo):
    # claude exits 3 after writing the file: an error that is not the model's
    first = drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "exit": 3}])
    assert first.returncode == 10, first.stdout + first.stderr
    assert halt(repo) == ("build-error", "01.1")
    assert not (repo / "src/one.txt").exists()  # restored, so the rerun starts from a clean tree
    # files the user adds or edits between runs are theirs: no restore may delete or revert them
    (repo / "notes/mine.txt").parent.mkdir()
    (repo / "notes/mine.txt").write_text("mine\n")
    (repo / "src/base.txt").write_text("edited\n")
    # the rerun does not prepare again, builds 01.1 and halts at 01.2, before any review
    second = drive(repo, [BUILD_ONE, {**BUILD_TWO, "exit": 3}])
    assert second.returncode == 10, second.stdout + second.stderr
    assert calls(repo) == 2
    assert halt(repo) == ("build-error", "01.2")
    assert read(repo, "01.1.json")["record"]["commit"]
    assert not read(repo, "01.2.json")["record"].get("commit")
    assert (repo / "notes/mine.txt").read_text() == "mine\n"
    assert (repo / "src/base.txt").read_text() == "edited\n"
    assert git(repo, "show", "--name-only", "--format=", "HEAD").split() == ["src/one.txt"]


def test_process_feedback_recorded(repo):
    prepare = {"report": "Nothing to change.\nProcess: None\nResult: unchanged"}
    one = {**BUILD_ONE, "report": "Wrote one.\nProcess: an earlier concern\n"
                                  "Process: the packet missed the test helper\nResult: done"}
    two = {**BUILD_TWO, "report": "Wrote two.\nResult: done\nProcess: after the result"}
    review = {**REVIEW, "report": "Reviewed.\nProcess: the diff was long\nVerdict: ready"}
    result = drive(repo, [prepare, one, two, review, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    assert read(repo, "01.1.json")["record"]["attempts"][-1]["feedback"] == "the packet missed the test helper"
    assert read(repo, "01.2.json")["record"]["attempts"][-1]["feedback"] == "after the result"
    # the first run of each stage: the conformance pass is the first review run
    runs = {r["stage"]: r for r in reversed(read(repo, "phase.json")["record"]["runs"])}
    assert "feedback" not in runs["prepare"]
    assert runs["prepare"]["why"] == "Result: unchanged"
    assert runs["review"]["feedback"] == "the diff was long"
    assert runs["review"]["why"] == "Verdict: ready"


def test_halt_history(repo):
    stamp = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"
    assert drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "exit": 3}]).returncode == 10
    [first] = read(repo, "phase.json")["record"]["halts"]
    assert {k: first[k] for k in ("step", "stage", "reason", "cleared")} == \
        {"step": "build", "stage": "01.1", "reason": "build-error", "cleared": None}
    assert re.fullmatch(stamp, first["raised"])
    assert drive(repo, [BUILD_ONE, {**BUILD_TWO, "exit": 3}]).returncode == 10
    cleared, second = read(repo, "phase.json")["record"]["halts"]
    assert {**cleared, "cleared": None} == first and re.fullmatch(stamp, cleared["cleared"])
    assert (second["stage"], second["cleared"]) == ("01.2", None)
    result = drive(repo, [BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    assert [h["cleared"] is not None for h in read(repo, "phase.json")["record"]["halts"]] == [True, True]


def test_refused_commit_rejects_attempt(repo):
    # 01.1 edits a committed one.txt to what it already holds, so the commit finds no changed files
    (repo / "src/one.txt").write_text("one\n")
    one = read(repo, "01.1.json")
    one["brief"]["files"][0]["action"] = "edit"
    (repo / PHASE / "01.1.json").write_text(json.dumps(one))
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "one")
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE])
    assert result.returncode == 10, result.stdout + result.stderr
    assert halt(repo) == ("build-error", "01.1")
    attempt = read(repo, "01.1.json")["record"]["attempts"][-1]
    assert attempt["result"] == "rejected" and "no changed files" in attempt["why"]


def test_build_adding_plan_file_is_undone(repo):
    added = {**BUILD_ONE["files"], PHASE + "/01.3.json": "{}"}
    result = drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "files": added}, REVISED_NOTHING])
    assert result.returncode == 10, result.stdout + result.stderr
    assert not (repo / PHASE / "01.3.json").exists()
    assert halt(repo) == ("revise-capped", "01.1")  # the retry's only pair is used up, so it revises
    attempt = read(repo, "01.1.json")["record"]["attempts"][-1]
    assert (attempt["result"], attempt["why"]) == ("rejected", "edited the plan")


def test_stalled_call_is_undone_and_run_again(repo):
    result = drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "sleep": 2}, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE], stall=0.5)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(repo) == 7
    # the stall is recorded as an error, not a try of the pair, at the cap the build was routed with
    stall, built = read(repo, "01.1.json")["record"]["attempts"]
    assert (stall["result"], stall["exit"], stall["cost"], stall["cap"]) == ("error", 7, None, built["cap"])
    assert built["result"] == "accepted"
    # the stalled try's folder is kept beside the rerun's
    work = repo.parent / "work"
    stalled = next(work.glob("*-build-01.1.stalled-1"))
    assert (stalled / "stall.md").read_text().startswith("Stopped: ")
    assert (work / stalled.name.removesuffix(".stalled-1") / "report.md").exists()


# a call claude refused for usage: its rate-limit event is rejected (the reset already passed, so no wait)
REFUSED = {"events": [{"type": "rate_limit_event", "written_at": "2026-12-02T23:26:37Z", "rate_limit_info": {
    "status": "rejected", "unifiedWindows": {"five_hour": {"utilization": 1, "resetsAt": 1796255400},
                                             "seven_day": {"utilization": 0.81, "resetsAt": 1796299200}}}}],
           "report": "", "exit": 1}


def test_refused_call_waits_and_runs_again(repo):
    result = drive(repo, [REVISED_NOTHING, REFUSED, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    # the refused try is not recorded as an attempt, and its folder is kept beside the rerun's
    assert [x["result"] for x in read(repo, "01.1.json")["record"]["attempts"]] == ["accepted"]
    refused = next((repo.parent / "work").glob("*-build-01.1.rejected-1"))
    assert (refused.parent / refused.name.removesuffix(".rejected-1") / "report.md").exists()


# a background task the fake lists and never ends
BACKGROUND = [{"type": "system", "subtype": "background_tasks_changed",
               "tasks": [{"task_id": "b1", "task_type": "local_bash", "description": "Run slow loop"}]}]


def test_background_stall_halts_at_once(repo):
    result = drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "events": BACKGROUND, "sleep": 2}], stall=30, task_stall=0.5)
    assert result.returncode == 10, result.stdout + result.stderr
    assert calls(repo) == 2  # no second call
    assert halt(repo) == ("stalled", "01.1")
    assert not (repo / "src/one.txt").exists()
    assert [x["exit"] for x in read(repo, "01.1.json")["record"]["attempts"]] == [10]
    stall = next((repo.parent / "work").glob("*-build-01.1")) / "stall.md"
    verdict = stall.read_text().splitlines()[0]
    assert "waiting on background task `Run slow loop`" in verdict
    detail = read(repo, "phase.json")["record"]["halt"]["detail"]
    assert verdict in detail and str(stall) in detail
    # exit 7 reruns once instead, keeping the stalled try's folder beside the rerun's
    result = drive(repo, [{**BUILD_ONE, "sleep": 2}, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE], stall=0.5)
    assert result.returncode == 0, result.stdout + result.stderr
    stalled = next((repo.parent / "work").glob("*-build-01.1.stalled-1"))
    assert (stalled / "stall.md").exists()
    assert (stalled.parent / stalled.name.removesuffix(".stalled-1") / "report.md").exists()


def test_second_stall_halts(repo):
    stalled = {**BUILD_ONE, "sleep": 2}
    result = drive(repo, [REVISED_NOTHING, stalled, stalled], stall=0.5)
    assert result.returncode == 10, result.stdout + result.stderr
    assert halt(repo) == ("stalled", "01.1")
    assert not (repo / "src/one.txt").exists()
    assert [x["exit"] for x in read(repo, "01.1.json")["record"]["attempts"]] == [7, 7]


def test_stalled_prepare_runs_again(repo):
    stalled = {**REVISED_NOTHING, "sleep": 2}
    assert drive(repo, [stalled, stalled], stall=0.5).returncode == 10
    runs = read(repo, "phase.json")["record"]["runs"]
    assert [(x["stage"], x["exit"]) for x in runs] == [("prepare", 7), ("prepare", 7)]
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(repo) == 6  # the prepare ran again


def test_background_stalled_prepare_runs_again(repo):
    stalled = {**REVISED_NOTHING, "events": BACKGROUND, "sleep": 2}
    assert drive(repo, [stalled], stall=30, task_stall=0.5).returncode == 10
    runs = read(repo, "phase.json")["record"]["runs"]
    assert [(x["stage"], x["exit"]) for x in runs] == [("prepare", 10)]
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(repo) == 6  # the prepare ran again


def test_budget_stop_goes_to_reviser(repo):
    plan = repo / PLAN_DIR
    # several pairs, so a middle stage has a step down its ladder
    efforts = ["low", "medium", "high", "xhigh", "max"]
    (plan / "models-available.json").write_text(json.dumps({**AVAILABLE, "models": [
        {"id": f"gpt-9-{name}", "efforts": efforts, "match": MATCHES[name]} for name in ("luna", "terra", "sol", "astra", "nova")]}))
    for sid in ("01.1", "01.2"):
        s = json.loads((plan / f"01-demo/{sid}.json").read_text())
        # coding need 1 with one thinking item: routed a thinking step up, so a step down is left
        s["brief"]["model_basis"].update(J=2, K=1)
        (plan / f"01-demo/{sid}.json").write_text(json.dumps(s))
    for cmd in ([SCRIPTS / "select-models.py", plan / "models-available.json", "--table", TABLE,
                 "--out", plan / "models.md"], [SCRIPTS / "plan-check.py", plan, "--repo", repo]):
        subprocess.run([sys.executable, *cmd], check=True, capture_output=True)
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "more pairs")
    stop = {"report": "", "exit": 8}
    # 01.1 stops, the reviser leaves it unchanged, its next build is one step down; 01.2 stops and is revised
    steps = [REVISED_NOTHING, stop, REVISED_NOTHING, BUILD_ONE, stop, raise_two(2), BUILD_TWO, REVIEW, *PRACTICE]
    result = drive(repo, steps)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls(repo) == len(steps)
    lines = result.stderr.splitlines()
    assert "[driver] stage 01.1: revising: its build reached its budget" in lines, result.stderr
    one = read(repo, "01.1.json")["record"]["attempts"]
    assert [x["result"] for x in one] == ["stopped", "accepted"]
    # one step down on this frontier keeps the model and lowers the thinking
    assert one[1]["model"] == one[0]["model"] and efforts.index(one[1]["effort"]) < efforts.index(one[0]["effort"])
    two = read(repo, "01.2.json")
    assert two["brief"]["revision"] == 2
    assert [(x["revision"], x["result"]) for x in two["record"]["attempts"]] == [(1, "stopped"), (2, "accepted")]


def test_build_gets_current_excerpts(tmp_path):
    # 01.1 drops `gone` and moves `target` down; 01.2 cites both as they were at the phase's start, and the pack
    # shows `gone` from the start
    one = stage("Edit code", "first", "src/code.py", STAGES["01.1"]["brief"]["tests"])
    one["brief"]["files"][0]["action"] = "edit"
    # another file, so 01.1's excerpt is not merged into 01.2's in the prepare's pack
    one["brief"]["context"]["code_read"] = [{"where": "src/base.txt:1", "shows": "base", "fact": "the base line"}]
    two = stage("Write two", "after 01.1", "src/two.txt")
    two["brief"]["context"]["code_read"] = [
        {"where": "src/code.py:3-4", "shows": "def target", "fact": "the target"},
        {"where": "src/code.py:1-2", "shows": "def gone", "fact": "the gone one"}]
    (tmp_path / "repo/src").mkdir(parents=True)
    (tmp_path / "repo/src/code.py").write_text("def gone():\n    pass\ndef target():\n    return 1\n")
    repo = make_repo(tmp_path, PLAN, {"01-demo/01.1.json": one, "01-demo/01.2.json": two})
    moved = {"files": {"src/code.py": "# a\n# b\n# c\ndef target():\n    return 1\n"}, "report": "Moved.\nResult: done"}
    result = drive(repo, [REVISED_NOTHING, moved, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    prompt = next((repo.parent / "work").glob("*-build-01.2")).joinpath("prompt.md").read_text()
    # the pack ends the inputs, after the packet and a blank line, under its own heading only
    assert prompt.count("\nContext pack:\n") == prompt.count("\nCheck times:\n") == 1
    assert "\nCheck times:\n- test -f src/two.txt: not yet run\n\nContext pack:\n" in prompt
    pack = prompt.split("\nContext pack:\n")[1]
    start = read(repo, "phase.json")["record"]["start_commit"]
    assert "Not found:\nnone\n" in pack
    assert f"### src/code.py:1-4 as of {start} (changed by this phase)\n1: def gone():\n2:     pass\n" in pack
    assert "### src/code.py:1-5\n1: # a\n2: # b\n3: # c\n4: def target():\n5:     return 1\n" in pack
    assert f"Changes since {start}:" in pack
    assert "-def gone():\n-    pass\n+# a\n+# b\n+# c\n" in pack
    # the prepare runs before any stage, so its pack holds both stages' excerpts as the files were at the start
    prepare = next((repo.parent / "work").glob("*-prepare")).joinpath("prompt.md").read_text()
    assert prepare.count("\nContext pack:\n") == 1 and "\n\nContext pack:\n" in prepare
    prepare_pack = prepare.split("\nContext pack:\n")[1]
    assert "### src/base.txt:1-1\n1: base\n" in prepare_pack
    assert "### src/code.py:1-4\n1: def gone():\n2:     pass\n3: def target():\n4:     return 1\n" in prepare_pack


def test_review_diff_has_function_context(tmp_path):
    # 01.1 changes one line deep in long(); 01.2 cites long(), so its build's pack diffs the file too
    one = stage("Edit code", "first", "src/code.py", STAGES["01.1"]["brief"]["tests"])
    one["brief"]["files"][0]["action"] = "edit"
    two = stage("Write two", "after 01.1", "src/two.txt")
    two["brief"]["context"]["code_read"] = [{"where": "src/code.py:1", "shows": "def long", "fact": "long"}]
    body = "".join(f"    x{i} = {i}\n" for i in range(10))
    (tmp_path / "repo/src").mkdir(parents=True)
    (tmp_path / "repo/src/code.py").write_text(f"def long():\n{body}")
    repo = make_repo(tmp_path, PLAN, {"01-demo/01.1.json": one, "01-demo/01.2.json": two})
    edit = {"files": {"src/code.py": "def long():\n" + body.replace("x8 = 8", "x8 = 80")},
            "report": "Edited.\nResult: done"}
    result = drive(repo, [REVISED_NOTHING, edit, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    pack = {step: next((repo.parent / "work").glob(f"*-{step}")).joinpath("prompt.md").read_text()
            .split("\nContext pack:\n")[1].split("\nChanges since ")[1] for step in ("build-01.2", "review")}
    assert "+    x8 = 80\n" in pack["build-01.2"] and "\n def long():\n" not in pack["build-01.2"]
    assert "\n def long():\n     x0 = 0\n" in pack["review"] and "+    x8 = 80\n" in pack["review"]
    start = read(repo, "phase.json")["record"]["start_commit"]
    assert f"\n- Diff of the phase: `git diff --function-context {start}`\n" in review_inputs(repo)


def test_review_inputs_scoped(tmp_path):
    # both stages cite the same lines; 01.1 is of a joined kind, and the phase has no integration or docs stage
    cite = {"where": "src/code.py:1-2", "shows": "def shared", "fact": "the shared one"}
    one, two = (stage(title, order, path, tests) for title, order, path, tests in
                [("Write one", "first", "src/one.txt", STAGES["01.1"]["brief"]["tests"]),
                 ("Write two", "after 01.1", "src/two.txt", ())])
    briefs = {sid: {**s, "brief": {**s["brief"], "kind": kind,
                                   "context": {**s["brief"]["context"], "code_read": [cite]}}}
              for sid, s, kind in [("01.1", one, "skeleton+interfaces"), ("01.2", two, "internals")]}
    plan = {**PLAN, "phases": [{**PLAN["phases"][0], "kind": "work"},
                               {"phase": "02", "dir": "02-docs", "name": "docs", "kind": "docs",
                                "depends_on": ["01"]}]}
    (tmp_path / "repo/src").mkdir(parents=True)
    (tmp_path / "repo/src/code.py").write_text("def shared():\n    pass\n")
    repo = make_repo(tmp_path, plan, {**{f"01-demo/{sid}.json": s for sid, s in briefs.items()},
                                      "02-docs/phase.json": PHASE_JSON,
                                      "02-docs/02.1.json": stage("Write docs", "after 01.2", "docs.md")})
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    prompt = next((repo.parent / "work").glob("*-review")).joinpath("prompt.md").read_text()
    assert "\n- Stage kinds in this phase: skeleton, interfaces, internals\n" in prompt
    assert prompt.count("\nContext pack:\n") == 1
    pack = prompt.split("\nContext pack:\n")[1]
    assert pack.count("### src/code.py:1-2\n1: def shared():\n2:     pass\n") == 1
    start = read(repo, "phase.json")["record"]["start_commit"]
    assert f"Changes since {start}:" in pack
    assert "+one\n" in pack and "+two\n" in pack


def with_handoff(step, *lines):
    """STEP with a Handoff section of LINES before its report's last line."""
    *body, end = step["report"].splitlines()
    return {**step, "report": "\n".join([*body, "**Handoff**", *lines, end])}


def call_inputs(work, label):
    """The inputs.md of each call folder in WORK with that label, in call order."""
    return [(p / "inputs.md").read_text() for p in sorted(work.iterdir(), key=lambda p: (len(p.name), p.name))
            if p.is_dir() and p.name.split("-", 1)[1] == label]


def test_handoffs_reach_later_calls(repo):
    result = drive(repo, [REVISED_NOTHING, with_handoff(BUILD_ONE, "one.txt is read by nothing yet"), BUILD_TWO,
                          REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    [two] = call_inputs(repo.parent / "work", "build-01.2")
    for text in (two, review_inputs(repo)):
        assert "Handoffs from earlier sessions:\n\nHandoff from build-01.1:\none.txt is read by nothing yet" in text


def test_retry_told_why(tmp_path):
    repo = many_pairs(tmp_path / "ladder", STAGES)
    steps = [REVISED_NOTHING, {"report": "Wrote nothing.\nResult: done"}, BUILD_ONE, BUILD_TWO, REVIEW, *PRACTICE]
    result = drive(repo, steps)
    assert result.returncode == 0, result.stdout + result.stderr
    first, retry = call_inputs(tmp_path / "ladder/work", "build-01.1")
    assert "Previous try failed" not in first
    assert ("- Previous try failed: check failed\n  - cat src/one.txt && echo warn >&2\n"
            "    cat: src/one.txt: No such file or directory\n") in retry, retry


def test_failed_try_handoff_marked(repo):
    steps = [REVISED_NOTHING, BUILD_ONE, with_handoff({"report": "Wrote two.\nResult: done"}, "two.txt is missing"),
             raise_two(2), BUILD_TWO, REVIEW, *PRACTICE]
    result = drive(repo, steps)
    assert result.returncode == 0, result.stdout + result.stderr
    [_, retry] = call_inputs(repo.parent / "work", "build-01.2")
    assert "Handoff from build-01.2 (failed try):\ntwo.txt is missing" in retry


def three_phases(tmp_path, phase_json=PHASE_JSON, code_read=()):
    """Phases 01 and 02 of work, then 03 of docs depending on both, each with PHASE_JSON; stages 02.1 and 03.1 cite
    CODE_READ."""
    plan = {**PLAN, "phases": [{**PLAN["phases"][0], "kind": "work"},
                               {"phase": "02", "dir": "02-more", "name": "More", "kind": "work", "depends_on": []},
                               {"phase": "03", "dir": "03-docs", "name": "Docs", "kind": "docs",
                                "depends_on": ["01", "02"]}]}
    # 01.1 opens phase 01 as its skeleton+interfaces stage, so the phase passes plan-check's layers rule
    opening = {"01.1": "skeleton+interfaces"}
    work = {f"01-demo/{sid}.json": {**s, "brief": {**s["brief"], "kind": opening.get(sid, "internals")}}
            for sid, s in STAGES.items()}
    three, four = stage("Write three", "first", "src/three.txt"), stage("Write four", "first", "src/four.txt")
    three["brief"]["kind"] = "internals"
    # the work stages are estimated over 150 lines, so each phase stands for a real phase (small-phase rule)
    for s in [three, *work.values()]:
        s["brief"]["files"] = [{**f, "lines": "over 150"} for f in s["brief"]["files"]]
    for s in (three, four):
        s["brief"]["context"]["code_read"] = list(code_read)
    return make_repo(tmp_path, plan, {**work, "01-demo/phase.json": phase_json, "02-more/phase.json": phase_json,
                                      "02-more/02.1.json": three, "03-docs/phase.json": phase_json,
                                      "03-docs/03.1.json": four})


def phase_steps(phase, path, *handoff):
    review = {"files": {f"{PLAN_DIR}/{phase}/review.json": json.dumps({"findings": [], "verdict": "ready"})},
              "report": "Reviewed.\nVerdict: ready"}
    return [REVISED_NOTHING, {"files": {path: "x\n"}, "report": "Wrote it.\nResult: done"},
            with_handoff(review, *handoff) if handoff else review, *practice(f"{PLAN_DIR}/{phase}")]


def test_dependent_phase_gets_review_summary(tmp_path):
    r = three_phases(tmp_path)
    steps = [REVISED_NOTHING, BUILD_ONE, with_handoff(BUILD_TWO, "build note of 01"),
             with_handoff(phase_steps("01-demo", "src/one.txt")[2], "review summary of 01"), *practice()]
    for phase, run in (("01-demo", steps), ("02-more", phase_steps("02-more", "src/three.txt")),
                       ("03-docs", phase_steps("03-docs", "src/four.txt"))):
        result = drive(r, run, phase=f"{PLAN_DIR}/{phase}", work=False)
        assert result.returncode == 0, result.stdout + result.stderr
    # a build's other phases' handoffs are in its context.md; the other calls still get them inline
    texts = {d: [p.read_text() + (p.parent / "context.md").read_text() if p.parent.name.endswith("-build-03.1")
                 else p.read_text() for p in (r / PLAN_DIR / "runs" / d).glob("*/*/inputs.md")]
             for d in ("02-more", "03-docs")}
    assert len(texts["02-more"]) == 5 and len(texts["03-docs"]) == 5
    assert not any("of 01" in t for t in texts["02-more"])
    assert all("Handoff from review:\nreview summary of 01" in t and "build note of 01" not in t
               for t in texts["03-docs"])


def test_build_call_context_file(tmp_path):
    r = three_phases(tmp_path)
    folder = r / PLAN_DIR / "runs" / "01-demo" / "20260101T000000Z" / "01-review"
    folder.mkdir(parents=True)
    (r / PLAN_DIR / "runs" / ".gitignore").write_text("*\n")
    (folder / "handoff.md").write_text("Handoff from review:\nreview summary of 01\n")
    result = drive(r, phase_steps("03-docs", "src/four.txt"), phase=PLAN_DIR + "/03-docs")
    assert result.returncode == 0, result.stdout + result.stderr
    [build] = [p for p in (tmp_path / "work").iterdir() if p.name.endswith("-build-03.1")]
    inline, reference = (build / "inputs.md").read_text(), (build / "context.md").read_text()
    assert inline.splitlines()[-1].startswith(f"- Reference: `{build / 'context.md'}`"), inline
    assert "Write four" in inline and "review summary of 01" not in inline
    assert reference.startswith("# Reference for 03.1\n") and "review summary of 01" in reference


def test_handoffs_capped(tmp_path):
    r = three_phases(tmp_path)
    runs = r / PLAN_DIR / "runs"
    runs.mkdir()
    (runs / ".gitignore").write_text("*\n")
    for k in range(7):  # 51 lines each, oldest first
        folder = runs / "01-demo" / f"2026010{k}T000000Z" / "01-build-01.1"
        folder.mkdir(parents=True)
        (folder / "handoff.md").write_text("\n".join(["Handoff from build-01.1:", *[f"seed {k} line"] * 50]) + "\n")
    long = [f"line {n}" for n in range(1, 61)]
    steps = phase_steps("03-docs", "src/four.txt")
    result = drive(r, [steps[0], with_handoff(steps[1], *long), *steps[2:]], phase=PLAN_DIR + "/03-docs")
    assert result.returncode == 0, result.stdout + result.stderr
    work = tmp_path / "work"
    [build] = [p for p in work.iterdir() if p.name.endswith("-build-03.1")]
    kept = (build / "handoff.md").read_text().splitlines()
    assert kept == ["Handoff from build-03.1:", *long[:50], "(10 more lines cut)"]
    # its 52 lines and four seeds of 51 fit in 300; the three oldest seeds are dropped
    [review] = call_inputs(work, "review")
    assert "(3 earlier handoffs dropped to keep them under 300 lines)" in review
    assert [k for k in range(7) if f"seed {k} line" in review] == [3, 4, 5, 6]
    assert "line 50\n(10 more lines cut)" in review


def test_stale_measured_finding_is_not_fixed(tmp_path, monkeypatch):
    # unit: the driver's own measured findings come only from a real measure, which a run-through cannot stage
    # without real over-limit code; resolved() keeps what the measure still shows and a reviewer's own finding
    monkeypatch.syspath_prepend(str(SCRIPTS))  # run-phase.py imports its sibling modules, as when run as a script
    spec = importlib.util.spec_from_file_location("run_phase_under_test", SCRIPTS / "run-phase.py")
    rp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rp)
    (tmp_path / "phase.json").write_text(json.dumps({"brief": {}, "record": {"start_commit": "abc"}}))
    monkeypatch.setattr(rp, "phase_measure", lambda c, stages, rec, kind: (
        [{"file": "src/a.py", "kind": "limit"}] if kind == "structure" else [], []))
    found = {("structure", 1, 0): {"file": "src/a.py", "kind": "limit", "by": "driver"},
             ("structure", 1, 1): {"file": "src/b.py", "kind": "growth", "by": "driver"},
             ("reuse", 1, 0): {"file": "src/b.py", "kind": "duplicate"}}
    assert rp.resolved(SimpleNamespace(pdir=str(tmp_path)), {}, found) == [("structure", 1, 1)]
