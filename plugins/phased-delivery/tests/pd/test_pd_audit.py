"""O4: python3 -m pd.cli.audit prints the report audit.py prints, reviews included, and exits as it does."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

from pd.cli import audit as audit_cli
from test_audit import FILES, TESTS, git

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGIN / "scripts"
REVIEW = {"findings": [{"type": "structure", "kind": "split", "level": "medium", "severity": "should-fix",
                        "stage": "phase", "file": "src/report.py", "line": 4, "action": "fix", "size": "stage",
                        "evidence": "statements 60; moving steps 30-59 out reaches 30"}], "verdict": "ready"}
MANY = {"src/many.py": "".join(f"def f{i:02d}(x):\n    return x * {i}\n\n\n" for i in range(12))}
# a suggestion, a failed pass, an invalid review file and an empty review, for the top two hotspots
STEPS = [{"files": {".audit-reviews/01-structure.json": json.dumps(REVIEW)}}, {"exit": 1},
         {"files": {".audit-reviews/02-structure.json": "not json"}},
         {"files": {".audit-reviews/02-reuse.json": json.dumps({"findings": [], "verdict": "ready"})}}]


def old_audit(monkeypatch, capsys, *argv):
    """(exit code, stdout) of audit.py's main, loaded from its file, run with argv."""
    spec = importlib.util.spec_from_file_location("old_audit", SCRIPTS / "audit.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(sys, "argv", ["audit.py", *argv])
    try:
        code = module.main(list(argv))
    except SystemExit as e:
        code = e.code
    return code, capsys.readouterr().out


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


def test_matches_audit(tmp_path, monkeypatch, capsys):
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
    cases = [(), ("--hotspots", "1"), ("--out", str(tmp_path / "report.md")), ("--out", str(repo / "report.md")),
             ("--review",), ("--hotspots", "2", *review)]
    for args in cases:
        reset()
        old = old_audit(monkeypatch, capsys, "--repo", str(repo), *args)
        reset()
        assert pd_audit("--repo", str(repo), *args) == old, args
    assert "structure suggestion: medium split line 4" in old[1] and old[1].count("not reviewed") == 2
    assert git(repo, "status", "--porcelain", "--ignored") == status


def test_not_a_repository(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.setattr(sys, "argv", ["audit.py"])
    for repo in (tmp_path, tmp_path / "nope"):
        assert audit_cli.main(["--repo", str(repo)]) == 2
        captured = capsys.readouterr()
        assert (captured.out, captured.err) == ("", f"audit.py: --repo {repo} is not in a git repository\n")
