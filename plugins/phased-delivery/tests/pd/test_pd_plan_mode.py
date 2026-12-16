"""plan-mode: pd.cli.plan_mode's score, run in this process on a small repository."""

import contextlib
import io
import json

import pytest

from pd.cli import plan_mode


@pytest.fixture
def repo(tmp_path):
    """check_rate defined in app/ratelimit.py, called in app/views.py, named in docs.md, a binary file and a plan."""
    for path, text in {"app/views.py": "def login():\n    return check_rate(addr)\n",
                       "app/ratelimit.py": "def check_rate(addr):\n    pass\n", "docs.md": "check_rate limits logins\n",
                       "plan/01-rate.md": "# Phase 01: rate\n\nImplement with the implement-in-phases skill; check_rate\n",
                       "plan/models.md": "check_rate\n"}.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\0check_rate")
    return tmp_path


def main(*argv):
    """pd.cli.plan_mode.main(argv) in this process: (exit, problem rows, summary, empty when none printed)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = plan_mode.main([str(a) for a in argv])
    rows = [json.loads(x) for x in out.getvalue().splitlines()]
    return code, rows[:-1], rows[-1]["summary"] if rows else {}


def call(root, cmd, data):
    # the input lives outside the repository, so its own words are never found
    path = root.parent / f"{root.name}-in.json"
    path.write_text(json.dumps(data))
    return main(cmd, path, "--repo", root)


def form(**part):
    p = {"title": "rate", "kind": "interface", "files": [{"path": "app/ratelimit.py", "action": "edit"}],
         "lines": "under 30", "changes": ["check_rate"], **part}
    return {"request": "r", "opened": ["app/ratelimit.py"], "parts": [p], "unresolved": [], "open_questions": []}


# (id, command, input, the summary's expected fields)
ESTIMATES = [
    ("unresolved makes it quick", "score", {**form(), "unresolved": ["where sessions live"]},
     {"mode": "quick", "total": 3}),
]


@pytest.mark.parametrize("cmd, data, expected", [e[1:] for e in ESTIMATES], ids=[e[0] for e in ESTIMATES])
def test_estimates(repo, cmd, data, expected):
    code, rows, s = call(repo, cmd, data)
    assert code == 0 and rows == [], rows
    assert {k: s[k] for k in expected} == expected
    if cmd == "score" and data["parts"][0]["kind"] == "interface":
        assert s["parts"][0]["reach_files"] == ["app/views.py", "docs.md"]


def part(**changes):
    return lambda f: f["parts"][0].update(changes)
