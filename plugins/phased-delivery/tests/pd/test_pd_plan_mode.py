import contextlib
import io
import json

import pytest

from pd.cli import plan_mode
from pd.rules.mode import plan_parts, score


@pytest.fixture
def repo(tmp_path):
    for path, text in {"app/views.py": "def login():\n    return check_rate(addr)\n",
                       "app/ratelimit.py": "def check_rate(addr):\n    pass\n", "docs.md": "check_rate limits logins\n",
                       "plan/01-rate.md": "# Phase 01: rate\n\nImplement with the implement-in-phases skill; check_rate\n",
                       "plan/models.md": "check_rate\n"}.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\0check_rate")
    return tmp_path


def main(*argv):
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


def test_rescore_counts_no_deleted_lines_or_new_names():
    gone = {"path": "old/tool.sh", "action": "delete", "lines": "over 150"}
    edit = {"path": "fw.sh", "action": "edit", "lines": "under 30"}
    tool = {"kind": "cli", "name": "tool.sh", "used_by": ["run.sh"]}
    texts = {"old/tool.sh": "tool.sh --all", "fw.sh": "check() { :; }  # --dry"}
    stages = {"01.1": {"brief": {"title": "a", "files": [gone], "provides": [tool]}},
              "01.2": {"brief": {"title": "b", "files": [gone, edit], "provides": []}}}
    parts = plan_parts([stages], texts)
    assert [(p["kind"], p["lines"], p["changes"]) for p in parts] == [("removal", "under 30", []),
                                                                     ("internal", "under 30", [])]
    assert score(parts, [], [])[:2] == ("direct", 2)
    split = {"01.1": {"brief": {"title": "a", "kind": "skeleton", "files": [edit], "provides": []}},
             "01.2": {"brief": {"title": "b", "kind": "internals", "files": [{**edit, "lines": "30-150"}],
                                 "provides": []}}}
    [combined] = plan_parts([split], texts)
    assert combined["lines"] == "30-150" and edit["lines"] == "under 30"
    second = {**split["01.2"]["brief"], "kind": "internals+integration"}
    assert score(plan_parts([{**split, "01.3": {"brief": second}}], texts), [], [])[:2] == ("direct", 2)
    # a contract the user uses is an interface, but `user` and `disk` are no files of its reach
    def rescored(kind, name):
        provided = {"kind": kind, "name": name, "used_by": ["user", "disk", "run.sh"]}
        [p] = plan_parts([{"01.1": {"brief": {"title": "c", "files": [edit], "provides": [provided]}}}], texts)
        return p["kind"], p["listed"]

    assert rescored("cli", "--dry") == rescored("function", "Firewall.check") == ("interface", {"run.sh"})
    # a name no edited file holds is new, whatever will use it
    assert rescored("cli", "--dry-run") == rescored("function", "recheck") == ("internal", set())
    edit["path"] = "worker.py"
    texts["worker.py"] = "def work(deadline):\n    return deadline\n"
    assert rescored("function", "deadline") == ("internal", set())
    assert rescored("function", "work") == ("interface", {"run.sh"})
    texts["worker.py"] = "try:\n    from fast import load\nexcept ImportError:\n    def load(): pass\nPoint = tuple\n"
    assert rescored("function", "load") == rescored("class", "Point") == ("interface", {"run.sh"})
    edit["path"] = "worker.go"
    texts["worker.go"] = "// run a brief job\nfunc (w *Worker) check() {\n\tload()\n}\n"
    assert rescored("function", "brief") == rescored("function", "load") == ("internal", set())
    assert rescored("function", "Worker.check") == ("interface", {"run.sh"})
