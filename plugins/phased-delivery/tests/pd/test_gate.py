"""Gate scenarios: pd.cli.build_check, run in this process, over temporary git repositories; one scenario also runs
scripts/plan-check.py on the plan."""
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
from pd.data.plan import SCHEMAS, SKILLS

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


def stage(title, order, files, checks, basis):
    return {"brief": {"revision": 1, "title": title, "kind": "docs", "order": order,
                      "files": [{**x, "lines": "under 30"} for x in files], "provides": [], "uses": [], "goal": title,
                      "context": {"builds_on": [], "code_read": [], "design": []},
                      "behaviour": [], "external_inputs": [], "tests": [], "done_when": ["it exists"],
                      "checks": checks, "out_of_scope": [],
                      "model_basis": {**dict.fromkeys("JRCKPVS", 0), **basis}},
            "record": {}}


STAGES = {
    "01.1": stage("Write a", "first", [{"path": "src/a.txt", "action": "edit", "role": "a"},
                                       {"path": "src/done.txt", "action": "create", "role": "done"}],
                  ["test -f src/done.txt"], {"J": 1}),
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


def bc(repo, *args):
    """Run pd.cli.build_check in this process; the fixture plan's records then pass their strict schemas."""
    result = in_process(repo, args)
    assert strict_problems(repo) == [], strict_problems(repo)
    return result


def record(repo, stage, model="opus", effort="high", code=0, tokens="1200", cost="0.40", *extra):
    return bc(repo, "record", PHASE, stage, "--tool", "claude-code", "--model", model, "--effort", effort,
              "--exit", str(code), "--tokens", tokens, "--cost", cost, *extra)


def build_a(repo):
    (repo / "src/a.txt").write_text("a2\n")
    (repo / "src/done.txt").write_text("done\n")


def message(repo):
    return git(repo, "log", "-1", "--format=%B", "HEAD")


def changed(repo):
    return git(repo, "show", "--name-only", "--format=", "HEAD").split()


def counting_call(repo, tmp_path, monkeypatch, check):
    """Start the phase with 01.1's check CHECK, inside a call whose commands folder is set; the call's checks.json."""
    edit_brief(repo, "01.1", checks=[check])
    git(repo, "commit", "-qam", "count check runs")
    assert bc(repo, "start", PHASE).returncode == 0
    (tmp_path / "call/commands").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_BUILD_COMMANDS", str(tmp_path / "call/commands"))
    return tmp_path / "call/checks.json"


def record_reruns_stale_checks(repo, tmp_path, monkeypatch):
    ran, fail = tmp_path / "ran", tmp_path / "fail"
    result = counting_call(repo, tmp_path, monkeypatch, f"echo run >> {ran} && test ! -f {fail}")
    build_a(repo)
    fail.write_text("")  # outside the tree: the failed run has the tree's fingerprint
    failed = bc(repo, "checks", PHASE, "01.1")
    assert failed.returncode == 1, failed.stderr
    fail.unlink()
    assert record(repo, "01.1", "opus", "high", 0, "1200", "0.40", "--reuse", str(result)).returncode == 0
    assert ran.read_text() == "run\n" * 2
    assert bc(repo, "checks", PHASE, "01.1").returncode == 0
    (repo / "src/a.txt").write_text("a3\n")
    assert record(repo, "01.1", "opus", "high", 0, "1200", "0.40", "--reuse", str(result)).returncode == 0
    assert ran.read_text() == "run\n" * 4
    assert not any(x.get("checks_reused") for x in stage_file(repo, "01.1")["record"]["attempts"])


def failed_check_then_retry(repo, tmp_path, monkeypatch):
    bc(repo, "start", PHASE)
    (repo / "src/a.txt").write_text("a2\n")
    first = record(repo, "01.1", "haiku", "high", 0, "500", "0.10")
    assert first.returncode == 1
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


def preexisting_edits_left_alone(repo, tmp_path, monkeypatch):
    (repo / "src/other.txt").write_text("mine\n")
    bc(repo, "start", PHASE)
    build_a(repo)
    assert record(repo, "01.1").returncode == 0
    assert bc(repo, "commit", PHASE, "01.1").returncode == 0
    assert "src/other.txt" not in changed(repo)
    assert " M src/other.txt" in git(repo, "status", "--porcelain")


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
    assert json.loads((repo / PHASE / "phase.json").read_text())["record"]["built"].startswith(stage_commit)
    assert f"Phase: {PHASE}" in message(repo)
    assert set(changed(repo)) >= {PHASE_MD, f"{PHASE}/phase.json", f"{PHASE}/01.1.json", f"{PHASE}/review.json",
                                   f"{PLAN_DIR}/plan.md"}
    assert git(repo, "status", "--porcelain") == ""


def revision_resets_ladder(repo, tmp_path, monkeypatch):
    def plan_check():
        result = subprocess.run(["python3", str(SCRIPTS / "plan-check.py"), PLAN_DIR], cwd=repo,
                                check=False, capture_output=True, text=True)
        rows = [json.loads(x) for x in result.stdout.splitlines()[:-1]]
        return result.returncode, [x["kind"] for x in rows if x["level"] == "error"]

    bc(repo, "start", PHASE)
    (repo / "src/a.txt").write_text("a2\n")
    for used_up in (0, 0, 1):
        assert record(repo, "01.1", "opus", "high").returncode == 1
        assert bc(repo, "can-try", PHASE, "01.1", "opus", "high").returncode == used_up
    assert plan_check() == (0, [])
    edit_brief(repo, "01.1", goal="Write a, edited")
    assert plan_check() == (1, ["revision"])
    attempts = stage_file(repo, "01.1")["record"]["attempts"]
    assert record(repo, "01.1", "sonnet", "high").returncode == 5
    assert stage_file(repo, "01.1")["record"]["attempts"] == attempts
    edit_brief(repo, "01.1", revision=2)
    assert plan_check() == (0, [])
    assert bc(repo, "can-try", PHASE, "01.1", "opus", "high").returncode == 0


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
        assert bc(repo, "can-try", PHASE, "01.2", "opus", "high").returncode == 0


SCENARIOS = [record_reruns_stale_checks, failed_check_then_retry, preexisting_edits_left_alone, finish_phase,
             revision_resets_ladder, check_broken_earlier_blocks]


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s.__name__ for s in SCENARIOS])
def test_gate_scenarios(scenario, repo, tmp_path, monkeypatch):
    scenario(repo, tmp_path, monkeypatch)


TEST_FILE = {"path": "tests/test_a.py", "action": "create", "role": "the tests", "lines": "under 30"}
STAGE_TESTS = [
    ("tests stage adds a test", "tests", (), "accepted", ""),
    ("tests stage also changes a non-test file", "tests", ("src/b.txt",), "failed",
     "changes non-test files: src/b.txt"),
]


@pytest.mark.parametrize("kind, others, result, why", [r[1:] for r in STAGE_TESTS], ids=[r[0] for r in STAGE_TESTS])
def test_attempt_adding_a_test_by_stage_kind(repo, kind, others, result, why):
    edit_brief(repo, "01.2", kind=kind, files=[TEST_FILE, *stage_file(repo, "01.2")["brief"]["files"]],
               tests=[{"test": "tests/test_a.py::test_new", "kind": "unit", "action": "writes", "proves": "it is new"}])
    git(repo, "commit", "-qam", "01.2 lists a test file")
    bc(repo, "start", PHASE)
    (repo / "tests").mkdir()
    (repo / "tests/test_a.py").write_text("def test_new():\n    assert True\n")
    for path in others:
        (repo / path).write_text("changed\n")
    record(repo, "01.2")
    attempt = stage_file(repo, "01.2")["record"]["attempts"][-1]
    assert (attempt["result"], attempt["why"]) == (result, why)
