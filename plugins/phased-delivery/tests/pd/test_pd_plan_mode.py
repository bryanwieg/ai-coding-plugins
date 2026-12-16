"""plan-mode: pd.cli.plan_mode sketch, locate, score and rescore run in this process on a small repository."""

import contextlib
import io
import json
from pathlib import Path

import pytest

from pd.cli import plan_mode

CASES = json.loads((Path(__file__).resolve().parents[1] / "mode_cases.json").read_text())
LOGIN_PAGE = [{"kind": "route", "name": "login_page", "shape": "GET /login", "used_by": ["user"]}]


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


def sketch(**part):
    return {**form(**part), "opened": []}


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


# (id, command, change to the form, the error kinds expected among those reported)
REFUSED = [
    ("edited file missing", "score", part(files=[{"path": "app/nope.py", "action": "edit"}]), "files"),
    ("created file exists", "score", part(files=[{"path": "app/views.py", "action": "create"}]), "files"),
    ("interface without changes", "score", part(changes=[]), "changes"),
    ("data without existing_data", "score", part(kind="data"), "schema"),
    ("lines not a bucket", "score", part(lines=40), "schema"),
    ("too many opened", "score", lambda f: f.update(opened=["docs.md"] * 6), "limit"),
    ("opened file missing", "score", lambda f: f.update(opened=["gone.py"]), "files"),
    ("score without files or sizes", "score", part(files=[], lines="unsure"), {"files", "lines"}),
    ("sketch opened a file", "sketch", lambda f: f.update(opened=["docs.md"]), None),
    ("sketch edits a missing file", "sketch", part(files=[{"path": "app/nope.py", "action": "edit"}]), None),
]


def plan(root, stages, existing, phases=1, docs=False):
    """Write a plan of phases work phases (only the first holding every stage) and a docs phase, and rescore it."""
    d = root / "docs" / "plan"
    ph = [{"phase": f"{i + 1:02}", "dir": f"{i + 1:02}-p", "name": "p", "kind": "skeleton"} for i in range(phases)]
    ph += [{"phase": f"{phases + 1:02}", "dir": f"{phases + 1:02}-d", "name": "d", "kind": "docs"}] if docs else []
    for i, p in enumerate(ph):
        (d / p["dir"]).mkdir(parents=True)
        for s in (stages if i == 0 else stages[:1]):
            (d / p["dir"] / f"{p['phase']}.{s['n']}.json").write_text(json.dumps({"brief": s["brief"], "record": {}}))
    (d / "plan.json").parent.mkdir(parents=True, exist_ok=True)
    (d / "plan.json").write_text(json.dumps({"format": 2, "existing": existing, "phases": ph}))
    code, _, s = main("rescore", d, "--repo", root)
    return code, s


def st(n, files, provides=(), lines="30-150"):
    return {"n": n, "brief": {"revision": 1, "title": "t", "order": "first",
                              "files": [{"path": f, "action": a, "role": "r", "lines": lines} for f, a in files],
                              "provides": list(provides), "uses": []}}


THREE = [st(1, [("app/new.py", "create")]), st(2, [("app/ratelimit.py", "edit")]),
         st(3, [("app/views.py", "edit")], LOGIN_PAGE, "under 30")]
