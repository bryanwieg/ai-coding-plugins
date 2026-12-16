"""The exits of pd.cli.usage_gate and pd.cli.claude_usage on saved usage readings, and the model rows
pd.cli.stage_stats reports for a range of commits; each command's main run in this process."""
import datetime
import json
import os
import subprocess
import time

import pytest

from pd.cli import claude_usage, stage_stats, usage_gate

HOUR, DAY = 3600, 86400
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def window(used, resets_in):
    return {"used_percentage": used, "resets_at": time.time() + resets_in}


@pytest.fixture
def save(tmp_path, monkeypatch):
    """Writes the status line's claude-usage.json holding the given windows, as if written `age` seconds ago."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))

    def write(age=0, **windows):
        path = tmp_path / "claude-usage.json"
        path.write_text(json.dumps({"rate_limits": windows}))
        os.utime(path, (time.time() - age, time.time() - age))
    return write


def stream(tmp_path, used):
    """A call's stream whose rate-limit event, written now, reports the weekly window used percent used."""
    event = {"type": "rate_limit_event", "written_at": datetime.datetime.now(datetime.UTC).isoformat(),
             "rate_limit_info": {"unifiedWindows": {"seven_day": {"utilization": used / 100,
                                                                  "resetsAt": time.time() + DAY}}}}
    path = tmp_path / "stream.jsonl"
    path.write_text(json.dumps(event) + "\n")
    return str(path)


# saved windows (None: no file), the newer stream's weekly percent (None: no stream), usage_gate's exit
GATE = [
    ("no reading", None, None, 3),
    ("a live window at the limit", {"five_hour": (95, HOUR)}, None, 5),
    ("a window over the limit that has reset", {"five_hour": (99, -HOUR)}, None, 0),
    ("the newer stream's reading wins", {"five_hour": (10, HOUR)}, 97, 5),
]


@pytest.mark.parametrize("saved, streamed, code", [row[1:] for row in GATE], ids=[row[0] for row in GATE])
def test_usage_gate_exit(tmp_path, save, saved, streamed, code):
    if saved is not None:
        save(age=HOUR, **{key: window(*value) for key, value in saved.items()})
    streams = [] if streamed is None else [stream(tmp_path, streamed)]
    assert usage_gate.main(streams) == code


# saved windows, claude_usage's exit: 0 on pace, 1 ahead of pace, 2 nearly out, 3 no data
PACE = [
    ("on pace", {"five_hour": (10, HOUR)}, 0),
    ("a week 60% used a day in is ahead", {"five_hour": (10, HOUR), "seven_day": (60, 6 * DAY)}, 1),
    ("nearly out", {"five_hour": (95, HOUR)}, 2),
    ("every window has reset", {"five_hour": (95, -HOUR)}, 3),
]


@pytest.mark.parametrize("saved, code", [row[1:] for row in PACE], ids=[row[0] for row in PACE])
def test_claude_usage_exit(save, saved, code):
    save(**{key: window(*value) for key, value in saved.items()})
    assert claude_usage.main([]) == code


# oldest first: plan p/01-a's stage 01.1 by opus, then plan p/02-b's 01.1 by sonnet on its third attempt and its
# 01.2 by opus, then a fix of each plan's 01.1
COMMITS = [
    ("01.1 Write a", "Stage: 01.1", "Plan: p/01-a", "Model: opus", "Effort: high", "Tokens: 10"),
    ("01.1 Write b", "Stage: 01.1", "Plan: p/02-b", "Model: sonnet", "Effort: medium", "Attempt: 3", "Tokens: 200",
     "Earlier-Attempt: opus high 150 60s checks failed", "Earlier-Attempt: haiku low 80 measured long"),
    ("01.2 Write c", "Stage: 01.2", "Plan: p/02-b", "Model: opus", "Effort: high", "Tokens: 300"),
    ("01.1 fix", "Fixes-Stage: 01.1", "Plan: p/02-b", "Model: opus", "Effort: high", "Tokens: 40"),
    ("01.1 old fix", "Fixes-Stage: 01.1", "Plan: p/01-a", "Model: sonnet", "Effort: medium"),
]


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV}, capture_output=True,
                          text=True, check=True).stdout


@pytest.fixture
def stats(tmp_path, monkeypatch, capsys):
    """Runs stage_stats in a repository of COMMITS: (exit, {model: its row's cells by column}, stderr)."""
    git(tmp_path, "init", "-q")
    for subject, *trailers in COMMITS:
        git(tmp_path, "commit", "-q", "--allow-empty", "-m", subject, "-m", "\n".join(trailers))
    monkeypatch.chdir(tmp_path)

    def run(rev_range=None):
        first = git(tmp_path, "rev-list", "--max-parents=0", "HEAD").strip()
        code = stage_stats.main([rev_range.replace("FIRST", first)] if rev_range else [])
        out, err = capsys.readouterr()
        table = [[cell.strip() for cell in line.strip("|").split("|")] for line in out.splitlines()
                 if line.startswith("|")]
        return code, {row[0]: dict(zip(table[0], row)) for row in table[2:] if "All" not in row[0]}, err
    return run


def test_stage_stats_fix_counts_for_the_builder_in_its_own_plan(stats):
    _, rows, _ = stats()
    assert {model: row["Fixes needed"] for model, row in rows.items()} == {"haiku": "0", "opus": "1", "sonnet": "1"}


def test_stage_stats_range_leaves_out_earlier_builds(stats):
    _, rows, _ = stats("FIRST..HEAD")
    assert {model: (row["Stages"], row["Fixes needed"]) for model, row in rows.items()} == {
        "haiku": ("0", "0"), "opus": ("1", "0"), "sonnet": ("1", "1")}


def test_stage_stats_earlier_attempts_are_charged_to_their_model(stats):
    _, rows, _ = stats()
    assert {model: (row["Failed tries"], row["Wasted"]) for model, row in rows.items()} == {
        "haiku": ("1", "80"), "opus": ("1", "150"), "sonnet": ("0", "0")}


def test_stage_stats_unreadable_range_reports_no_commits(stats):
    code, rows, err = stats("no-such-rev..HEAD")
    assert (code, rows) == (0, {}) and err
