"""plan-mode: pd.cli.plan_mode sketch, locate, score and rescore run in this process on a small repository.

The scripts/plan-mode.py wrapper is covered by test_live_commands.py; the pure scoring rules by test_plan_rules.py.
"""

import contextlib
import io
import json
from pathlib import Path

import pytest

from pd.cli import plan_mode
from pd.rules.mode import score

CASES = json.loads((Path(__file__).resolve().parents[1] / "mode_cases.json").read_text())
CHECK_RATE = [{"kind": "function", "name": "check_rate", "shape": "check_rate(addr)", "path": "app/ratelimit.py"}]
LOGIN_PAGE = [{"kind": "route", "name": "login_page", "shape": "GET /login", "used_by": ["user"]}]


@pytest.mark.parametrize("case", CASES, ids=[c["request"][:40] for c in CASES])
def test_calibration_cases(case):
    f = case["form"]
    mode, total, _, _ = score(f["parts"], f["open_questions"], f["unresolved"])
    assert mode == case["expected"], total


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


def test_locate_finds_mentions_and_names(repo):
    code, rows, s = call(repo, "locate", {"request": "r", "terms": ["CHECK_RATE", "ratelimit", "nothing"]})
    assert code == 0 and rows == []
    # the plan's rendered phase and model table, and the binary file, are not mentions
    assert {x["term"]: x["files"] for x in s["located"]} == {
        "CHECK_RATE": ["app/ratelimit.py", "app/views.py", "docs.md"], "ratelimit": ["app/ratelimit.py"], "nothing": []}
    code, rows, _ = call(repo, "locate", {"request": "r", "terms": list("abcdef")})
    assert code == 1 and rows[0]["kind"] == "limit"


# (id, command, input, the summary's expected fields)
ESTIMATES = [
    ("reach outside the part", "score", form(), {"mode": "direct", "total": 3}),
    ("unresolved makes it quick", "score", {**form(), "unresolved": ["where sessions live"]},
     {"mode": "quick", "total": 3}),
    ("existing data is full", "score", form(kind="data", existing_data=True), {"mode": "full"}),
    # check_rate has a user outside the part, which a removal fixes with it: weight 1, reach 1
    ("removal has no reach", "score", form(kind="removal", changes=[], lines="30-150"), {"mode": "direct", "total": 2}),
    ("sketch decides direct", "sketch", sketch(kind="internal", changes=[], files=[]),
     {"mode": "direct", "low": 1, "high": 1}),
    # check_rate is in 3 files, its own among them: reach 1 to 1.5, 2x2 -> 4 to 6
    ("sketch without paths spans reach", "sketch", sketch(files=[], lines="30-150"), {"mode": None, "low": 4, "high": 6}),
    ("sketch with paths", "sketch", sketch(), {"mode": "direct", "low": 3, "high": 3}),
    ("unsure lines span sizes", "sketch", sketch(kind="internal", changes=[], lines="unsure"),
     {"mode": None, "low": 1, "high": 5}),
    ("unsure architecture", "sketch", sketch(kind="architecture", lines="unsure"),
     {"mode": None, "low": 4.5, "high": 22.5}),
    ("sketch unresolved is undecided", "sketch", {**sketch(kind="internal", changes=[]), "unresolved": ["u"]},
     {"mode": None}),
    ("sketch unresolved but full", "sketch", {**sketch(kind="data", existing_data=True), "unresolved": ["u"]},
     {"mode": "full"}),
]


@pytest.mark.parametrize("cmd, data, expected", [e[1:] for e in ESTIMATES], ids=[e[0] for e in ESTIMATES])
def test_estimates(repo, cmd, data, expected):
    code, rows, s = call(repo, cmd, data)
    assert code == 0 and rows == [], rows
    assert {k: s[k] for k in expected} == expected
    if cmd == "score" and data["parts"][0]["kind"] == "interface":
        assert s["parts"][0]["reach_files"] == ["app/views.py", "docs.md"]


def test_internal_changes_ignored(repo):
    code, rows, s = call(repo, "score", form(kind="internal"))
    assert code == 0 and [r["kind"] for r in rows] == ["changes"] and s["parts"][0]["reach"] == 1


def test_reach_skips_doc_files(repo):
    for path in ("README.md", "docs/guide.md"):
        (repo / path).parent.mkdir(exist_ok=True)
        (repo / path).write_text("rate_window\n")
    assert call(repo, "score", form(changes=["rate_window"]))[2]["parts"][0]["reach_files"] == []
    (repo / "skills" / "x").mkdir(parents=True)
    (repo / "skills" / "x" / "SKILL.md").write_text("rate_window\n")
    assert call(repo, "score", form(changes=["rate_window"]))[2]["parts"][0]["reach_files"] == ["skills/x/SKILL.md"]


def test_docs_only_part_scores_nothing(repo):
    (repo / "README.md").write_text("how to log in\n")
    readme, code_file = {"path": "README.md", "action": "edit"}, {"path": "app/views.py", "action": "edit"}
    for files, total in (([readme], 0), ([readme, code_file], 5)):
        s = call(repo, "score", form(kind="internal", changes=[], lines="over 150", files=files))[2]
        assert (s["mode"], s["total"]) == ("direct" if total == 0 else "quick", total)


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


@pytest.mark.parametrize("cmd, change, kinds", [(c, ch, k if isinstance(k, set) else {k} - {None}) for _, c, ch, k in REFUSED],
                         ids=[r[0] for r in REFUSED])
def test_errors_withhold_mode(repo, cmd, change, kinds):
    data = form() if cmd == "score" else sketch()
    change(data)
    code, rows, s = call(repo, cmd, data)
    assert code == 1 and s["mode"] is None
    assert kinds <= {r["kind"] for r in rows if r["level"] == "error"}, rows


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


@pytest.mark.parametrize("docs", [False, True], ids=["work only", "with docs phase"])
def test_rescore_kinds_and_reach(repo, docs):
    code, s = plan(repo, THREE, CHECK_RATE, docs=docs)
    assert code == 0 and s["mode"] == "quick" and s["total"] == 1 + 6 + 3
    # the docs phase is no part
    assert [(p["title"][:3], p["kind"]) for p in s["parts"]] == [("01.", "new"), ("01.", "interface"),
                                                                 ("01.", "interface")]
    assert s["parts"][1]["reach_files"] == ["app/views.py", "docs.md"] and s["parts"][2]["reach_files"] == ["user"]


def test_rescore_skips_other_plans(repo):
    other = repo / "docs" / "other"
    (other / "01-x").mkdir(parents=True)
    (other / "01-x" / "phase.md").write_text("# Phase 01: x\n\nImplement with the implement-in-phases skill\n")
    (other / "plan.md").write_text("check_rate\n")
    (other / "plan.json").write_text('{"note": "check_rate"}\n')
    code, s = plan(repo, THREE[1:2], CHECK_RATE)
    assert code == 0 and s["parts"][0]["reach_files"] == ["app/views.py", "docs.md"]


# (id, stages, phases, docs, the mode)
STRUCTURE = [
    ("four stages", [st(i, [(f"app/f{i}.py", "create")], lines="under 30") for i in range(1, 5)], 1, False, "full"),
    ("two work phases", [st(1, [("app/f1.py", "create")], lines="under 30")], 2, False, "full"),
    ("one small stage", [st(1, [("app/f1.py", "create")], lines="under 30")], 1, False, "direct"),
    ("docs phase only", [st(1, [("README.md", "edit")])], 0, True, "direct"),
]


@pytest.mark.parametrize("stages, phases, docs, mode", [r[1:] for r in STRUCTURE], ids=[r[0] for r in STRUCTURE])
def test_rescore_structure(repo, stages, phases, docs, mode):
    code, s = plan(repo, stages, [], phases, docs)
    assert code == 0 and s["mode"] == mode
    assert phases or s == {"mode": "direct", "total": 0, "parts": [], "reasons": []}


def test_usage_errors(tmp_path):
    assert main("rescore", tmp_path / "nope")[0] == 2
    assert main("score")[0] == 2
    assert main("score", tmp_path / "nope.json")[0] == 2
