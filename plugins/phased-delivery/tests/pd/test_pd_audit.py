"""python3 -m pd.cli.audit's report on a small repository, reviews included, the linters it runs on
matching files, and the helper candidates' threshold and exclusions."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys

from conftest import refused_for_usage
import pytest

from pd.cli import audit
from pd.measure.helper_candidates import helper_candidates
from test_run_throughs import TOOL_NAMES, assert_one_move, continues, cut_off, first_on, launched

TESTS = Path(__file__).resolve().parents[1]
PLUGIN = TESTS.parent
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
LONG = "def build_report(rows):\n" + "".join(f"    rows.step{i}()\n" for i in range(60))
FILES = {"src/report.py": "import requests\n\n\n" + LONG + "\n\nbuild_report(requests.get('x'))\n",
         "src/tools.py": "def alpha():\n    return 1\n\n\ndef beta():\n    return 2\n\n\ndef gamma():\n    return 3\n",
         "src/main.py": "from tools import alpha, beta, gamma\n\nprint(alpha(), beta(), gamma())\n",
         "tests/test_report.py": LONG.replace("build_report", "test_long"),
         "README.md": "notes\n"}
REVIEW = {"findings": [{"type": "structure", "kind": "split", "level": None, "severity": "should-fix",
                        "stage": "phase", "file": "src/report.py", "line": 4, "action": "fix", "size": "stage",
                        "fix_paths": ["src/report.py"], "removes": [],
                        "evidence": "statements 60; moving steps 30-59 out reaches 30"}], "verdict": "ready",
          "handoff": [], "process": None}
MANY = {"src/many.py": "".join(f"def f{i:02d}(x):\n    return x * {i}\n\n\n" for i in range(12))}
# a suggestion, a failed pass and no structured report, for the top three hotspots
STEPS = [{"structured": REVIEW}, {"exit": 1}, {}]


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV}, capture_output=True,
                          text=True, check=True).stdout


def values(report):
    """The report's lines that carry values, in order: no heading, blank line or indentation."""
    return [line.strip() for line in report.splitlines() if line.strip() and not line.startswith("#")]


def pd_audit(*argv):
    result = subprocess.run([sys.executable, "-m", "pd.cli.audit", *argv], check=False, capture_output=True, text=True,
                            env={**os.environ, "PYTHONPATH": str(PLUGIN)})
    return result.returncode, result.stdout


def fake_claude(tmp_path, monkeypatch):
    """A fake claude first on PATH, answering STEPS anew before each run."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "claude").write_text(f'#!/bin/sh\nexec sh "{TESTS / "fake-claude.sh"}" "$@"\n')
    (bin_dir / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    plan = tmp_path / "steps.json"
    monkeypatch.setenv("FAKE_CLAUDE_PLAN", str(plan))

    def reset():
        plan.write_text(json.dumps(STEPS))
        Path(f"{plan}.calls").unlink(missing_ok=True)
    return reset


# audit.py's reports of the repository below: the report.py hotspot, the nine many.py hotspots after it, the findings
HEAD = ("# Audit\n\n## Hotspots\n\n1. `src/report.py:4` build_report score 9\n"
        "   - high limit line 4 build_report: statements 60/25\n")
LISTED = "".join(f"{i + 2}. `src/many.py:{4 * i + 1}` f{i:02d} score 1\n"
                 f"   - low unreferenced line {4 * i + 1} f{i:02d}: references 0/1\n" for i in range(9))
FINDINGS = ("\n## Findings\n\n### src/many.py\n\n"
            + "".join(f"- low unreferenced line {4 * i + 1} f{i:02d}: references 0/1\n" for i in range(12))
            + "\n### src/report.py\n\n- high limit line 4 build_report: statements 60/25\n\n## Not measured\n\nnone\n"
            "\n## Helper candidates\n\nnone\n")
REVIEWED = ("   - structure suggestion: split line 4: statements 60; moving steps 30-59 out reaches 30\n"
            "2. `src/many.py:1` f00 score 1\n"
            "   - low unreferenced line 1 f00: references 0/1\n"
            "   - structure: not reviewed (exit 1)\n3. `src/many.py:5` f01 score 1\n"
            "   - low unreferenced line 5 f01: references 0/1\n"
            "   - structure: not reviewed (no valid structured report: must be object, got NoneType)\n")


def committed(repo, texts):
    for path, text in texts.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")


SC2086 = "warning: Double quote to prevent globbing and word splitting. [SC2086]"


def test_audit_lints_matching_files(tmp_path, monkeypatch):
    repo, marker, bin_dir = tmp_path / "r", tmp_path / "started", tmp_path / "bin"
    linters = [{"files": "*.sh", "command": ["shellcheck", "-f", "gcc"]}]
    committed(repo, {".phased-delivery/helpers.json": json.dumps({"linters": linters}), "README.md": "notes\n",
                     "tools/run.sh": "#!/bin/sh\necho $1\n"})
    bin_dir.mkdir()
    (bin_dir / "shellcheck").write_text(f"#!/bin/sh\ntouch '{marker}'\necho 'tools/run.sh:2:6: {SC2086}'\nexit 1\n")
    (bin_dir / "shellcheck").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    status, out = pd_audit("--repo", str(repo))
    assert status == 0 and "### tools/run.sh\n\n- medium lint line 2: shellcheck 1/0" in out
    assert "## Not measured\n\nnone\n" in out
    marker.unlink()
    status, out = pd_audit("--repo", str(repo), "--no-lint")
    assert status == 0 and " lint line " not in out and not marker.exists()
    assert "## Not measured\n\nnone\n" in out


def candidates(tmp_path, texts, settings=None):
    """helper_candidates of the texts, written under tmp_path and all listed."""
    for path, text in texts.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    return helper_candidates(str(tmp_path), sorted(texts), settings or {"helpers": []})


def modules(tmp_path, texts, settings=None):
    return {c["module"]: c["importers"] for c in candidates(tmp_path, texts, settings)}


def test_helper_candidates_threshold(tmp_path):
    two = {"lib/log.py": "", "a/x.py": "import lib.log\n", "b/y.py": "from lib import log\n",
           "lib/own.py": "import lib.log\n", "tests/test_log.py": "import lib.log\n"}
    assert modules(tmp_path / "1", two) == {}
    found = candidates(tmp_path / "2", {**two, "c/z.py": "from lib.log import write\n"})
    assert found == [{"module": "lib/log.py", "importers": ["a/x.py", "b/y.py", "c/z.py"],
                      "draft": {"name": "log", "rules": "", "interface": {"where": "lib/log.py:1", "shows": ""}}}]


GO_MOD = "module example.com/app\n\ngo 1.22\n"
GO_USER = 'package {}\n\nimport (\n\t"fmt"\n\t"example.com/app/pkg/log"\n)\n'


def test_helper_candidates_exclusions(tmp_path):
    lib = {f"lib/{m}.py": "" for m in ("log", "named", "old")}
    users = {f"{d}/m.py": "from lib import log, named, old\n" for d in "abc"}
    go = {"go.mod": GO_MOD, "pkg/log/b.go": "package log\n", "pkg/log/a.go": "package log\n",
          **{f"{d}/m.go": GO_USER.format(d) for d in "abc"}}
    helper = {"name": "named", "rules": "", "forbid": [], "interface": {"where": "lib/named.py:1", "shows": ""}}
    gohelper = {**helper, "name": "golog", "interface": {"where": "pkg/log/b.go:1", "shows": ""}}
    settings = {"helpers": [helper, gohelper], "reference": ["lib/old.py"]}
    assert list(modules(tmp_path / "1", {**lib, **users, **go}, settings)) == ["lib/log.py"]
    assert list(modules(tmp_path / "2", {**lib, **users, **go})) == ["lib/log.py", "lib/named.py", "lib/old.py",
                                                                    "pkg/log"]


def test_matches_audit(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    committed(repo, {**FILES, **MANY})
    status = git(repo, "status", "--porcelain", "--ignored")
    available = tmp_path / "available.json"  # the fixture table's only offered row is the pass pick
    available.write_text(json.dumps({"tool": "claude-code", "subagent_model_choice": "allowed",
                                     "models": [{"id": "gpt-9-sol", "efforts": ["high"], "match": "Model C"}]}))
    reset = fake_claude(tmp_path, monkeypatch)
    review = ("--review", "--available", str(available), "--table", str(TESTS / "fixtures" / "models.json"))
    cases = [((), (0, HEAD + LISTED + FINDINGS)), (("--hotspots", "1"), (0, HEAD + FINDINGS)),
             (("--out", str(tmp_path / "report.md")), (0, HEAD + LISTED + FINDINGS)),
             (("--out", str(repo / "report.md")), (2, "")), (("--review",), (2, "")),
             (("--hotspots", "3", *review), (0, HEAD + REVIEWED + FINDINGS))]
    for args, expected in cases:
        reset()
        code, report = pd_audit("--repo", str(repo), *args)
        assert (code, values(report)) == (expected[0], values(expected[1])), args
    unusable = tmp_path / "unusable.json"  # no tool offers a row, so no tool is run
    unusable.write_text(json.dumps({"tool": "claude-code", "subagent_model_choice": "allowed",
                                    "models": [{"id": "unlisted", "efforts": ["high"]}]}))
    code, report = pd_audit("--repo", str(repo), "--hotspots", "1", "--review", "--available", str(unusable), *review[3:])
    line = next(line for line in report.splitlines() if "not reviewed (no-tool" in line)
    assert code == 0 and str(unusable) in line and "models.md" not in line and "models-available.json" not in line
    assert git(repo, "status", "--porcelain", "--ignored") == status


def reviewed_on(tmp_path, monkeypatch, capsys, offer, steps):
    """The report of an audit whose reviews of the top two hotspots take steps, and the tool of each call."""
    repo = tmp_path / "r"
    claude = {"tool": "claude-code", "subagent_model_choice": "allowed",
              "models": [{"id": "gpt-9-sol", "efforts": ["high"], "match": "Model C"}]}
    committed(repo, {**FILES, **MANY, "plan/models-available.json": json.dumps(claude)})
    fake_claude(tmp_path, monkeypatch)
    table = offer(repo, repo / "plan", TESTS / "fixtures" / "models.json")
    (tmp_path / "steps.json").write_text(json.dumps(steps))
    assert audit.main(["--repo", str(repo), "--hotspots", "2", "--review", "--table", str(table),
                       "--available", str(repo / "plan" / "models-available.json")]) == 0
    calls = map(json.loads, (tmp_path / "steps.json.calls").read_text().splitlines())
    return capsys.readouterr().out, ["claude-code" if "-p" in call else "codex" for call in calls]


def test_audit_reviews_on_codex_when_claude_cannot_take_calls(tmp_path, monkeypatch, capsys, only_codex):
    report, tools = reviewed_on(tmp_path, monkeypatch, capsys, only_codex, [{"structured": REVIEW}] * 2)
    assert tools == ["codex", "codex"]
    assert report.count("structure suggestion: split line 4") == 2


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_refused_audit_review_leaves_the_copy_as_it_was(tmp_path, monkeypatch, capsys, claude_first):
    originals = {"src/report.py": FILES["src/report.py"], "src/many.py": MANY["src/many.py"]}
    refused = refused_for_usage(files=dict.fromkeys(originals, "overwritten\n"))
    seen = {"structured": REVIEW, "run": [f"cp {path} {tmp_path / Path(path).name}" for path in originals]}
    report, tools = reviewed_on(tmp_path, monkeypatch, capsys, claude_first, [refused, seen, {"structured": REVIEW}])
    assert tools == ["claude-code", "codex", "codex"]
    assert {path: (tmp_path / Path(path).name).read_text() for path in originals} == originals
    assert "structure suggestion: split line 4" in report


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_a_refused_audit_review_runs_again_on_the_other_tool(tmp_path, monkeypatch, capsys, claude_first):
    steps = [refused_for_usage(), {"structured": REVIEW}, {"structured": REVIEW}]
    report, tools = reviewed_on(tmp_path, monkeypatch, capsys, claude_first, steps)
    assert tools == ["claude-code", "codex", "codex"]
    assert report.count("structure suggestion: split line 4") == 2 and "not reviewed" not in report


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_audit_moves_between_tools(tmp_path, monkeypatch, capsys, claude_first):
    for tool in TOOL_NAMES:
        with monkeypatch.context() as patched:
            _audit_moves(tmp_path / tool, patched, capsys, claude_first, tool)


def _audit_moves(tmp, monkeypatch, capsys, offer, tool):
    tmp.mkdir()

    def offered(*args):
        table = offer(*args)
        first_on(tool, monkeypatch, tmp)
        return table
    steps = [*cut_off(tool, "refused"), {"structured": REVIEW}, {"structured": REVIEW}]
    feed = io.StringIO()
    with contextlib.redirect_stderr(feed):
        report, _ = reviewed_on(tmp, monkeypatch, capsys, offered, steps)
    other = TOOL_NAMES[1 - TOOL_NAMES.index(tool)]
    calls = launched(tmp)
    assert [x[0] for x in calls] == [tool, other, other], calls
    assert not any(continues(argv) for _, argv, _ in calls), calls
    # the hotspot and its measured findings, the input lines of the refused review
    refused, rerun = ({line for line in prompt.splitlines() if "src/" in line} for _, _, prompt in calls[:2])
    assert refused and refused <= rerun, (refused, rerun)
    assert report.count("structure suggestion: split line 4") == 2 and "not reviewed" not in report
    assert_one_move(feed.getvalue(), "structure src/report.py:4", tool, "refused")
