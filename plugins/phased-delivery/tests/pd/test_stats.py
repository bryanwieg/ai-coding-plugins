"""O1: python3 -m pd.cli.stage_stats prints the work report stage-stats.sh prints, its model rows sorted."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

from pd.render.stats import render
from pd.rules.stats import FIELDS, tally

PLUGIN = Path(__file__).resolve().parents[2]
AWK = Path(__file__).parent / "fixtures" / "stage-stats-awk.sh"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

# oldest first; the first is START, outside the range
COMMITS = [
    ("01.1 Write a", "Stage: 01.1", "Plan: p/01-a", "Model: opus", "Effort: high", "Tokens: 10"),
    ("01.1 Write b", "Stage: 01.1", "Plan: p/02-b", "Tool: claude-code", "Model: sonnet", "Effort: medium",
     "Attempt: 3", "Tokens: 200", "Seconds: 120", "Beyond-Pack: 4", "Test-Runs: 2", "Output-Tokens: 600",
     "Model-Seconds: 30", "Earlier-Attempt: opus high 150 60s checks failed, twice",
     "Earlier-Attempt: haiku low 80 measured long"),
    ("01.2 Write c", "Stage: 01.2", "Plan: p/02-b", "Tool: codex", "Model: opus", "Effort: high", "Tokens: 300",
     "Seconds: 90", "Beyond-Pack: unknown", "Test-Runs: 1", "Output-Tokens: 90",
     "Earlier-Attempt: opus high unknown ?s timed out"),
    ("03.1 Write d", "Stage: 03.1", "Model: fable"),
    ("01.1 fix", "Fixes-Stage: 01.1", "Plan: p/02-b", "Model: opus", "Effort: high", "Tokens: 40", "Seconds: 30"),
    ("03.1 fix", "Fixes-Stage: 03.1", "Model: fable", "Tokens: 5"),
    ("01.1 old fix", "Fixes-Stage: 01.1", "Plan: p/01-a", "Model: sonnet", "Effort: medium"),
    ("09.9 fix", "Fixes-Stage: 09.9"),
    ("plain commit",),
]


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV},
                          capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    for subject, *trailers in COMMITS:
        git(tmp_path, "commit", "-q", "--allow-empty", "-m", subject, *(["-m", "\n".join(trailers)] * bool(trailers)))
    return tmp_path


def run(repo, cmd):
    return subprocess.run(cmd, cwd=repo, env={**os.environ, **GIT_ENV, "PYTHONPATH": str(PLUGIN)},
                          check=False, capture_output=True, text=True)


def sorted_rows(report):
    """report with its model rows, between the table's rule and its All row, sorted by model then effort."""
    lines = report.split("\n")
    start, end = lines.index("| " + " | ".join(["---"] * 15) + " |") + 1, lines.index(
        next(x for x in lines if x.startswith("| **All** |")))
    return "\n".join(lines[:start] + sorted(lines[start:end], key=lambda x: x.split(" | ")[:2]) + lines[end:])


def test_matches_stage_stats(repo):
    start = git(repo, "rev-list", "--max-parents=0", "HEAD").strip()
    reports = {}
    for args in ([f"{start}..HEAD"], [], ["no-such-rev..HEAD"]):
        old = run(repo, ["sh", str(AWK), *args])
        new = run(repo, [sys.executable, "-m", "pd.cli.stage_stats", *args])
        assert (new.returncode, new.stdout, new.stderr) == (old.returncode, sorted_rows(old.stdout), old.stderr)
        reports[" ".join(args)] = new
    assert "3 accepted stages, 4 later fixes." in reports[f"{start}..HEAD"].stdout
    assert "Range `HEAD`: 4 accepted stages, 4 later fixes." in reports[""].stdout
    unread = reports["no-such-rev..HEAD"]
    assert "0 accepted stages, 0 later fixes." in unread.stdout and unread.stderr


def commits(*shapes):
    return [{**dict.fromkeys(FIELDS, ""), **shape} for shape in shapes]


TALLIES = {
    "missing trailers": (commits({"Stage": "01.1", "Model": "opus"}), [
        ("| opus | default | - | 1 | 1/1 | 1/1 | 0 | 0 | 0 (+1 unknown) | 0.0 (+1 unknown) | 0 (+1 unknown) "
         "| 0 (+1 unknown) | 0 | n/a | n/a |")]),
    "earlier attempts": (commits({"Stage": "01.1", "Model": "sonnet", "Effort": "high", "Attempt": "3",
                                  "Tokens": "100", "Seconds": "60", "Beyond-Pack": "0", "Test-Runs": "0",
                                  "Earlier-Attempt": "opus high 50 30s checks failed\x1eopus high 20 timed out"}), [
        "| opus | high | - | 0 | 0/0 | 0/0 | 2 | 0 | 70 | 0.5 (+1 unknown) | 0 | 0 | 70 | n/a | n/a |",
        "| sonnet | high | - | 1 | 0/1 | 0/1 | 0 | 0 | 100 | 1.0 | 0 | 0 | 0 | 100 | n/a |",
        "- 01.1 accepted from sonnet high on attempt 3; earlier opus high (50 tokens): checks failed",
        "- 01.1 accepted from sonnet high on attempt 3; earlier opus high (20 tokens): timed out"]),
    "fixes": (commits({"Fixes-Stage": "01.1", "Plan": "a", "Model": "sonnet", "Effort": "high", "Tokens": "5",
                       "subject": "fix a", "hash": "abc"},
                      {"Fixes-Stage": "03.1", "Model": "opus", "subject": "fix c", "hash": "def"},
                      {"Fixes-Stage": "02.1", "Plan": "a", "subject": "fix b", "hash": "123"},
                      {"Stage": "01.1", "Plan": "a", "Model": "opus", "Effort": "high"},
                      {"Stage": "03.1", "Plan": "b", "Model": "opus", "Effort": "high", "Tool": "codex"}), [
        "Range `R`: 2 accepted stages, 3 later fixes.",
        "| opus | high | codex | 2 | 2/2 | 0/2 | 0 | 2 |",
        "- 01.1 (built by opus high): fix a; by sonnet high, 5 tokens [abc]",
        "- 03.1 (built by opus high): fix c; by opus default, unknown tokens [def]",
        "- 02.1 (built by outside this range): fix b; by ? default, unknown tokens [123]"]),
    "speed": (commits({"Stage": "01.1", "Model": "opus", "Tokens": "9", "Output-Tokens": "300", "Model-Seconds": "3"},
                      {"Stage": "01.2", "Model": "opus", "Tokens": "4", "Output-Tokens": "300"}), [
        "| 0 | 6 | 100 |", ("| **All** | | | 2 | 2/2 | 2/2 | 0 | 0 | 13 | 0.0 (+2 unknown) | 0 (+2 unknown) "
                           "| 0 (+2 unknown) | 0 | | 100 |"), "### Reruns\n\nNone.\n"]),
}


@pytest.mark.parametrize("name", TALLIES)
def test_tally(name):
    shapes, lines = TALLIES[name]
    report = render("R", tally(shapes))
    for line in lines:
        assert line in report, report
