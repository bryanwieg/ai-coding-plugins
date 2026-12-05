"""O4: python3 -m pd.cli.audit prints the report audit.py printed, reviews included, and exits as it did; the old
reports are captured."""
import json
import os
from pathlib import Path
import subprocess
import sys

from pd.cli import audit as audit_cli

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
REVIEW = {"findings": [{"type": "structure", "kind": "split", "level": "medium", "severity": "should-fix",
                        "stage": "phase", "file": "src/report.py", "line": 4, "action": "fix", "size": "stage",
                        "evidence": "statements 60; moving steps 30-59 out reaches 30"}], "verdict": "ready"}
MANY = {"src/many.py": "".join(f"def f{i:02d}(x):\n    return x * {i}\n\n\n" for i in range(12))}
# a suggestion, a failed pass, an invalid review file and an empty review, for the top two hotspots
STEPS = [{"files": {".audit-reviews/01-structure.json": json.dumps(REVIEW)}}, {"exit": 1},
         {"files": {".audit-reviews/02-structure.json": "not json"}},
         {"files": {".audit-reviews/02-reuse.json": json.dumps({"findings": [], "verdict": "ready"})}}]


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV}, capture_output=True,
                          text=True, check=True).stdout


def pd_audit(*argv):
    result = subprocess.run([sys.executable, "-m", "pd.cli.audit", *argv], capture_output=True, text=True,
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
            + "\n### src/report.py\n\n- high limit line 4 build_report: statements 60/25\n\n## Not measured\n\nnone\n")
REVIEWED = ("   - structure suggestion: medium split line 4: statements 60; moving steps 30-59 out reaches 30\n"
            "   - reuse: not reviewed (exit 1)\n2. `src/many.py:1` f00 score 1\n"
            "   - low unreferenced line 1 f00: references 0/1\n   - structure: not reviewed (no valid review file: "
            "JSONDecodeError Expecting value: line 1 column 1 (char 0))\n")


def test_matches_audit(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    for path, text in {**FILES, **MANY}.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    status = git(repo, "status", "--porcelain", "--ignored")
    available = tmp_path / "available.json"  # the fixture table's only offered row is the pass pick
    available.write_text(json.dumps({"tool": "claude-code", "subagent_model_choice": "allowed",
                                     "models": [{"id": "gpt-9-sol", "efforts": ["high"], "match": "Model C"}]}))
    reset = fake_claude(tmp_path, monkeypatch)
    review = ("--review", "--available", str(available), "--table", str(TESTS / "fixtures" / "models.json"))
    cases = [((), (0, HEAD + LISTED + FINDINGS)), (("--hotspots", "1"), (0, HEAD + FINDINGS)),
             (("--out", str(tmp_path / "report.md")), (0, HEAD + LISTED + FINDINGS)),
             (("--out", str(repo / "report.md")), (2, "")), (("--review",), (2, "")),
             (("--hotspots", "2", *review), (0, HEAD + REVIEWED + FINDINGS))]
    for args, expected in cases:
        reset()
        assert pd_audit("--repo", str(repo), *args) == expected, args
    assert git(repo, "status", "--porcelain", "--ignored") == status


def test_not_a_repository(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.setattr(sys, "argv", ["audit.py"])
    for repo in (tmp_path, tmp_path / "nope"):
        assert audit_cli.main(["--repo", str(repo)]) == 2
        captured = capsys.readouterr()
        assert (captured.out, captured.err) == ("", f"audit.py: --repo {repo} is not in a git repository\n")
