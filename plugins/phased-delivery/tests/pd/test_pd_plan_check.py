"""plan-check: pd.cli.plan_check run in this process on a small rate-limit plan, its variants in tables.

Nothing here starts a Python process.
"""

import contextlib
import copy
import io
import json
import re
import subprocess
import types

import pytest

from pd.cli import plan_check
from pd.services.plan_check import render_plan
from pd.services.script_tests import script_tests

SPEC = "Users must log in. Five failed logins from one address within a minute get 429."
BASIS = {"J": 1, "R": 1, "C": 1, "K": 1, "P": 1, "V": 0, "S": 0}
P1 = "01-rate-limit/"

PLAN = {
    "format": 2, "description": "Login rate limit", "goal": "Limit failed logins.", "why": "Stop guessing.",
    "size": {"verdict": "full", "evidence": ["a shared contract changes"]},
    "outcomes": [{"id": "O1", "title": "limit", "observable": "the sixth failed login answers 429",
                  "how_to_check": "test client posts /login six times",
                  "sources": [{"doc": "spec", "section": "Goals", "quote": "Five failed logins from one address"}]}],
    "decisions": [{"id": "D1", "text": "Counts live in memory.", "reason": "single process", "phases": ["all"]}],
    "existing": [{"kind": "function", "name": "login", "shape": "login() -> Response", "path": "app/views.py"}],
    "phases": [{"phase": "01", "dir": "01-rate-limit", "name": "rate limit", "kind": "docs", "depends_on": []}],
}

PHASE = {"brief": {"role": "r", "why": "w", "how": "h", "before": "No limit.", "after": "Logins are limited.",
                   "assumptions": [], "test_budget": "1 min", "notes": []},
         "record": {}}


def stage(title, order, lines, files, provides, uses):
    return {"brief": {"revision": 1, "title": title, "kind": "docs", "order": order,
                      "files": [{**x, "lines": lines} for x in files], "provides": provides, "uses": uses, "goal": "g",
                      "context": {"builds_on": [], "code_read": [], "design": []},
                      "behaviour": [], "external_inputs": [], "tests": [], "done_when": ["pytest passes"],
                      "checks": ["python -m pytest -q tests/test_limit.py -k limit"], "out_of_scope": [],
                      "model_basis": {**BASIS, "C": 2} if provides else dict(BASIS)},
            "record": {}}


# the example plan: file path relative to the plan folder -> content
FILES = {
    "plan.json": PLAN,
    P1 + "phase.json": PHASE,
    P1 + "01.1.json": stage("limiter", "first", "30-150",
                            [{"path": "app/ratelimit.py", "action": "create", "role": "holds check_rate"}],
                            [{"kind": "function", "name": "check_rate", "shape": "check_rate(addr: str) -> bool",
                              "used_by": []}], []),
    P1 + "01.2.json": stage("wire it in", "after 01.1", "under 30",
                            [{"path": "app/views.py", "action": "edit", "role": "login calls check_rate"},
                             {"path": "tests/test_limit.py", "action": "create", "role": "the outcome test"}],
                            [], ["check_rate", "login"]),
}
SIXTH = {"test": "tests/test_limit.py::test_sixth", "kind": "outcome", "action": "writes", "proves": "p", "outcome": "O1"}
STALE = {"where": "app/views.py:1", "shows": "def logout", "fact": "f"}


def brief(f, sid):
    return f[f"{sid[:2]}-p/{sid}.json" if f"{sid[:2]}-p/{sid}.json" in f else f"{P1}{sid}.json"]["brief"]


def changed(*changes):
    f = copy.deepcopy(FILES)
    for change in changes:
        change(f)
    return f


def write(root, files):
    """The example repository (app/views.py, spec.md) and FILES under root/plan, replacing any plan there."""
    (root / "app").mkdir(parents=True, exist_ok=True)
    if not (root / "app" / "views.py").exists():
        (root / "app" / "views.py").write_text("def login():\n    return render()\n")
    (root / "spec.md").write_text(SPEC)
    for name, data in files.items():
        path = root / "plan" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))


def main(argv):
    """pd.cli.plan_check.main(argv) in this process: (exit, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = plan_check.main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


def run(root, files, *extra):
    """Write files and check the plan: (exit, problem rows, summary)."""
    write(root, files)
    code, out, _ = main([root / "plan", "--repo", root, "--spec", root / "spec.md", *extra])
    rows = [json.loads(x) for x in out.splitlines()]
    return code, rows[:-1], rows[-1]["summary"]


def commit_base(root):
    """Commit everything under root as a new repository: (git command prefix, the commit)."""
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        subprocess.run(git + cmd, check=True)
    return git, subprocess.run(git + ["rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()


def errors(rows):
    return {x["kind"] for x in rows if x["level"] == "error"}


def phase_md(root, phase=P1):
    return (root / "plan" / phase / "phase.md").read_text()


# --- plan shapes the tables use ---------------------------------------------------------------------------------

def work_phase(f):
    """Phase 01 builds code, so a docs phase 02 follows it."""
    f["plan.json"]["phases"] = [{**f["plan.json"]["phases"][0], "kind": "work"},
                                {"phase": "02", "dir": "02-p", "name": "docs", "kind": "docs", "depends_on": ["01"]}]
    f["02-p/phase.json"] = PHASE
    f["02-p/02.1.json"] = stage("docs", "after 01.2", "under 30",
                                [{"path": "app/views.py", "action": "edit", "role": "r"}], [], ["login"])


def kinds(k1, k2):
    """01.1 and 01.2 of kinds k1 and k2 (None drops the field), in a work phase."""
    def change(f):
        work_phase(f)
        for sid, kind in (("01.1", k1), ("01.2", k2)):
            brief(f, sid).update(kind=kind) if kind else brief(f, sid).pop("kind")
    return change


def work(title, path, uses=(), provides=(), action="create"):
    # estimated over 150 lines, so a phase of one such stage stands for a real phase (small-phase rule)
    s = stage(title, "first", "over 150", [{"path": path, "action": action, "role": "r"}], list(provides), list(uses))
    s["brief"].update(kind="internals", checks=[f"python -m {path.removesuffix('.py').replace('/', '.')}"])
    return s


def docs(sid):
    return stage("docs", "first", "under 30", [{"path": f"docs/{sid}.md", "action": "create", "role": "r"}], [], [])


def foreign_decision(f):
    """A docs phase 02 with its own decision D2, which phase 01's file does not define."""
    work_phase(f)
    f["plan.json"]["decisions"].append({"id": "D2", "text": "Docs come last.", "reason": "r", "phases": ["02"]})


def phased(depends, stages):
    """Phase 01 is the example's, later phases NN-p, the last of them docs; depends: phase -> depends_on."""
    def change(f):
        last = max(depends)
        f["plan.json"]["phases"] = [{"phase": n, "dir": P1[:-1] if n == "01" else f"{n}-p", "name": n,
                                     "kind": "docs" if n == last else "work", "depends_on": d}
                                    for n, d in sorted(depends.items())]
        # 01.1 opens the work phase 01, so its internals stage passes the layers rule, and 01.2 over 150 lines
        # stands for a real phase beside the others (small-phase rule)
        brief(f, "01.1")["kind"] = "skeleton+interfaces"
        brief(f, "01.2").update(kind="internals",
                               files=[{**x, "lines": "over 150"} for x in brief(f, "01.2")["files"]],
                               checks=["python -c 'from app import views'"])
        for sid, s in stages.items():
            f[f"{sid[:2]}-p/phase.json"] = PHASE
            f[f"{sid[:2]}-p/{sid}.json"] = s
    return change


def deps(depends, uses):
    return phased({"01": [], "02": depends, "03": ["01", "02"]},
                  {"02.1": work("two", "app/two.py", uses), "03.1": docs("03.1")})


def sixth_listed(f):
    """01.2 committed with its outcome test: only an unbuilt stage is refused for listing tests."""
    brief(f, "01.2")["tests"].append(dict(SIXTH))
    f[P1 + "01.2.json"]["record"] = {"commit": "abc1234"}


def set_(sid, **fields):
    return lambda f: brief(f, sid).update(fields)


def append(sid, *path):
    """A change appending path[-1] to the list at brief(sid)[path[0]]...[path[-2]]."""
    def change(f):
        target = brief(f, sid)
        for key in path[:-2]:
            target = target[key]
        target[path[-2]].append(path[-1])
    return change


def cite(where, shows):
    return {"where": where, "shows": shows, "fact": "f"}


# --- errors: (id, change, flags, error kinds expected, rendering blocked) -------------------------------------------
ERRORS = [
    ("existing and provided", lambda f: (f["plan.json"]["phases"][0].update(
        provides=[{"kind": "function", "name": "login", "shape": "login() -> Response", "used_by": []}]),
        brief(f, "01.1")["provides"][0].update(shape="check_rate(a, b, c, *d, e, **g) -> bool")), (), {"existing", "params"}, False),
    ("quote not in spec",
     lambda f: f["plan.json"]["outcomes"][0]["sources"][0].update(quote="Ten failed logins"), (), {"quote"}, False),
    ("order loop", set_("01.1", order="after 01.2"), (), {"order"}, False),
    ("cite shows other text", append("01.2", "context", "code_read", STALE), (), {"cite"}, True),
    ("note names another phase's decision", lambda f: (
        kinds("interfaces", "internals")(f), foreign_decision(f), f[P1 + "phase.json"]["brief"]["notes"].append("Follows D2.")), (), {"standalone"}, False),
    ("use without provider", lambda f: brief(f, "01.1")["provides"].clear(), (), {"ref"}, True),
    ("docs phase not last", lambda f: (
        f["plan.json"]["phases"].append({"phase": "02", "dir": "02-p", "name": "more", "kind": "work",
                                         "depends_on": []}),
        f.update({"02-p/phase.json": PHASE, "02-p/02.1.json": stage(
            "more", "after 01.2", "under 30", [{"path": "app/views.py", "action": "edit", "role": "r"}], [],
            ["login"])})), (), {"phase", "kind", "depends"}, False),
    ("written test unrun", lambda f: (sixth_listed(f), set_("01.2", checks=["python -m pytest -q tests/test_limit.py::test_other"])(f)),
     (), {"tests"}, False),
    ("phase uses an undeclared phase", deps([], ["check_rate"]), (), {"depends"}, False),
]


@pytest.mark.parametrize("change, flags, expected, blocked", [r[1:] for r in ERRORS], ids=[r[0] for r in ERRORS])
def test_errors(tmp_path, change, flags, expected, blocked):
    code, rows, summary = run(tmp_path, changed(change), *flags)
    assert code == 1 and errors(rows) == expected, rows
    assert not blocked or summary["rendered"] == []


# --- passes: (id, change, flags); each checks with no error ---------------------------------------------------------
PASSES = [
    ("example", lambda _: None, ()),
    ("valid citation", append("01.2", "context", "code_read", cite("app/views.py:1-2", "def login")), ()),
    ("unknown record field", lambda f: f[P1 + "01.1.json"]["record"].update(attempts=[NEWER_ATTEMPT]), ()),
    ("existing path deleted by a built stage", lambda f: (
        f["plan.json"]["existing"][0].update(path="app/gone.py"), f[P1 + "01.1.json"]["record"].update(commit="abc1234"),
        brief(f, "01.1")["files"].append({"path": "app/gone.py", "action": "delete", "role": "r", "lines": "under 30"})), ()),
    ("note names its phase's decision", lambda f: f[P1 + "phase.json"]["brief"]["notes"].append("Follows D1."), ()),
]
NEWER_ATTEMPT = {"revision": 1, "n": 1, "fix": False, "tool": "claude-code", "model": "opus", "effort": "high",
                 "exit": 0, "tokens": None, "cost": None, "cap": None, "tool_calls": None, "premium": False,
                 "result": "accepted", "why": "", "commit": "abc", "newer_field": 1}


@pytest.mark.parametrize("change, flags", [r[1:] for r in PASSES], ids=[r[0] for r in PASSES])
def test_passes(tmp_path, change, flags):
    code, rows, _ = run(tmp_path, changed(change), *flags)
    assert code == 0 and not errors(rows), rows


# --- a tests stage: (id, its order, its extra file, kind of its phase, error kinds expected) ----------------------
def _tests_stage(order, extra, phase_kind):
    """01.1 internals, 01.2 a tests stage listing tests/test_limit.py (and extra), 01.3 integration; 01.2's phase is
    of kind phase_kind."""
    def change(f):
        work_phase(f)
        f["plan.json"]["phases"][0]["kind"] = phase_kind
        brief(f, "01.1").update(kind="internals", checks=["python -m app.ratelimit"])
        three = copy.deepcopy(f[P1 + "01.2.json"])
        three["brief"].update(kind="integration", order="after 01.1" if order == "after 01.3" else "after 01.2", files=[
            {"path": "app/views.py", "action": "edit", "role": "login calls check_rate", "lines": "under 30"}])
        two = f[P1 + "01.2.json"]
        two["brief"].update(kind="tests", order=order, uses=[], files=[
            {"path": "tests/test_limit.py", "action": "create", "role": "the outcome test", "lines": "under 30"},
            *[{"path": x, "action": "edit", "role": "r", "lines": "under 30"} for x in extra]])
        f[P1 + "01.3.json"] = three
        f["02-p/02.1.json"]["brief"]["order"] = "after 01.3"
    return change


TESTS_STAGE = [
    ("test files only, before integration", "after 01.1", (), "work", set()),
    ("lists a non-test file", "after 01.1", ("app/other.py",), "work", {"tests-file"}),
    ("ordered after integration", "after 01.3", (), "work", {"tests-order", "order"}),
    ("in the docs phase", "after 01.1", (), "docs", {"tests-phase"}),
]


@pytest.mark.parametrize("order, extra, phase_kind, expected", [r[1:] for r in TESTS_STAGE],
                         ids=[r[0] for r in TESTS_STAGE])
def test_tests_stage_checked(tmp_path, order, extra, phase_kind, expected):
    code, rows, _ = run(tmp_path, changed(_tests_stage(order, extra, phase_kind)))
    found = {k for k in errors(rows) if k.startswith("tests-") or k == "order"}
    assert found == expected, rows
    assert code == (1 if expected else 0), rows


# --- rendering ----------------------------------------------------------------------------------------------------


def test_renders_only_clean_phases(tmp_path):
    # phase 02 cites a missing file: a check renders phase 01 and the plan only; render_plan renders every phase
    def late(f):
        work_phase(f)
        for sid in ("01.1", "01.2"):
            brief(f, sid)["kind"] = "skeleton"
        f["02-p/02.1.json"] = docs("02.1")
        brief(f, "02.1")["context"]["code_read"] = [cite("app/nowhere.py:1", "s")]
    _, rows, summary = run(tmp_path, changed(late))
    assert summary["rendered"] == ["01-rate-limit/phase.md", "plan.md"] and errors(rows) == {"cite"}
    assert not (tmp_path / "plan" / "02-p" / "phase.md").exists()
    assert sorted(render_plan(str(tmp_path / "plan"))) == sorted(
        str(tmp_path / "plan" / p) for p in ("plan.md", "01-rate-limit/phase.md", "02-p/phase.md"))
    assert "# Phase 02: docs" in phase_md(tmp_path, "02-p")


def test_independent_phases_listed(tmp_path):
    def pairs(depends, stages):
        code, rows, _ = run(tmp_path, changed(phased({"01": [], **depends, "04": ["01", "02", "03"]},
                                                     {**stages, "04.1": docs("04.1")})))
        assert code == 0, rows
        md = (tmp_path / "plan" / "plan.md").read_text()
        section = md.split("## Independent phases")[1].split("\n## ")[0] if "## Independent phases" in md else ""
        return {tuple(re.findall(r"\b\d\d\b", x)) for x in section.splitlines() if x.startswith("- ")}

    two = {"kind": "function", "name": "two", "shape": "two()", "used_by": []}
    assert pairs({"02": [], "03": ["01"]}, {"02.1": work("two", "app/two.py"),
                                            "03.1": work("three", "app/three.py", ["check_rate"])}) == {
        ("01", "02"), ("02", "03")}
    assert pairs({"02": ["01"], "03": ["02"]}, {"02.1": work("two", "app/two.py", ["check_rate"], [two]),
                                                "03.1": work("three", "app/three.py", ["two"])}) == set()
    assert pairs({"02": [], "03": []}, {"02.1": work("two", "app/views.py", action="edit"),
                                        "03.1": work("three", "app/three.py")}) == {("01", "03"), ("02", "03")}


# --- checks that read the repository or the records ---------------------------------------------------------------


def test_repository_checks_skip_done_stages(tmp_path):
    def change(f):
        f[P1 + "01.1.json"]["record"]["commit"] = "abc1234"
        brief(f, "01.1")["context"]["code_read"].append(STALE)
        brief(f, "01.2")["context"]["code_read"].append(STALE)
    for path in ("app/ratelimit.py", "tests/test_limit.py"):
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text("")
    code, rows, _ = run(tmp_path, changed(change))
    assert code == 1 and {(x["where"].split("/")[0], x["kind"]) for x in rows if x["level"] == "error"} == {
        ("01.2", "files"), ("01.2", "cite")}, rows


def test_phase_scopes_repository_checks(tmp_path):
    def change(f):
        phased({"01": [], "02": ["01"]}, {"02.1": stage("more", "after 01.2", "under 30",
                                                        [{"path": "app/views.py", "action": "edit", "role": "r"}],
                                                        [], ["login"])})(f)
        for sid in ("01.1", "01.2"):
            f[f"{P1}{sid}.json"]["record"]["commit"] = "abc1234"
        f[P1 + "phase.json"] = {**PHASE, "record": {"built": "abc1234"}}
        brief(f, "02.1")["context"]["code_read"].append(STALE)
    files = changed(change)
    assert run(tmp_path, files, "--phase", "01")[0] == 0
    code, rows, _ = run(tmp_path, files, "--phase", "02")
    assert code == 1 and errors(rows) == {"cite"}, rows


def test_fixtures_named_must_be_listed(tmp_path):
    def found(text, *files):
        def change(f):
            brief(f, "01.2")["goal"] += " " + text
            brief(f, "01.2")["files"] += [{"path": p, "action": "create", "role": "r", "lines": "under 30"} for p in files]
        code, rows, _ = run(tmp_path, changed(change))
        return code, [x["msg"] for x in rows if x["kind"] == "fixture"]
    assert found("compare with tests/fixtures/old.json.") == (
        1, ["tests/fixtures/old.json is named but in no stage's files; list it where it is created"])
    assert found("compare with tests/fixtures/old.json", "tests/fixtures/old.json") == (0, [])
    assert found("compare with fixtures/old", "pkg/tests/fixtures/old")[1] == []
    (tmp_path / "tests" / "fixtures" / "old").mkdir(parents=True)
    (tmp_path / "tests" / "fixtures" / "old" / "a.json").write_text("{}")
    commit_base(tmp_path)
    assert found("read tests/fixtures/old") == (0, [])


def test_spec_numbers_warned(tmp_path):
    def warned(spec, done=None, *extra):
        (tmp_path / "rules.md").write_text(spec)
        files = changed(append("01.2", "done_when", done)) if done else FILES
        code, rows, _ = run(tmp_path, files, "--spec", spec and tmp_path / "rules.md", *extra)
        assert code == 0, rows
        return [x["msg"] for x in rows if x["kind"] == "spec-numbers"]
    unpinned = ["the spec's 10 is in no brief's behaviour, tests or done_when"]
    table = SPEC + "\n\n| Measured | Limit |\n|---|---|\n| Branches | 10 |\n"
    assert warned(table) == unpinned
    assert warned(table, "a check takes under 100 ms") == unpinned
    assert warned(table, "a function has at most 10 branches") == []
    assert warned(SPEC + " Run `check --max 10`.") == unpinned
    assert warned(SPEC + " At most 10 branches.") == []
    assert warned("") == []
    assert warned(table, None, "--outline") == []


def test_script_tests_accepts_an_acknowledged_test(tmp_path):
    # a tracked test naming a deleted file is an error until files, checks or unrun_tests names it
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_win.py").write_text("# runs tool.sh through powershell\n")
    ctx = {"git": types.SimpleNamespace(top=str(tmp_path)), "tracked": ["tests/test_win.py"]}
    b = {"files": [{"path": "bin/tool.sh", "action": "delete"}], "checks": []}
    unrun = [{"test": "tests/test_win.py", "reason": "cannot_run_on_gate_host"}]
    found = [{k: t for k, _, t in script_tests(x, ctx)} for x in (b, {**b, "unrun_tests": unrun})]
    assert [x["script-tests-removed"] for x in found] == [["tests/test_win.py"], []]


@pytest.mark.parametrize("rule, extra, code, level", [
    ("band-edge", [], 0, "warning"), ("band-edge", ["--phase", "01"], 0, "warning"),
    ("top-step", [], 1, "error"), ("top-step", ["--phase", "01"], 1, "error")])
def test_retired_item_rules_turn_item_errors_into_warnings(tmp_path, rule, extra, code, level):
    """An unbuilt brief with an unanswered item: warnings when a stored item has a retired rule, else errors."""
    from test_layered_plan import layered

    def stored(f):
        layered(f)
        f[P1 + "01.1.json"]["record"]["items"] = [{"id": "c1", "kind": "candidate", "rule": rule, "file": "",
                                                    "evidence": "e"}]
    got, rows, _ = run(tmp_path, changed(stored), *extra)
    found = [x for x in rows if x["kind"].startswith("item-")]
    assert got == code and found and {x["level"] for x in found} == {level}


def test_plan_only_refuses_an_unbuilt_contract_over_the_input_limit(tmp_path):
    contract = {"kind": "function", "name": "f", "shape": "f(a, b, c, d, e, g) -> int", "used_by": []}
    listed = {"path": "app/f.py", "action": "create", "lines": "30-150"}
    plan = changed(lambda f: f["plan.json"]["phases"][0].update(provides=[contract], files=[listed]))
    code, rows, _ = run(tmp_path, plan, "--plan-only")
    assert [(x["kind"], x["where"]) for x in rows if x["level"] == "error"] == [("params", "01")]
    assert code == 1
    (tmp_path / "app" / "f.py").write_text("def f(a, b, c, d, e, g):\n    return a\n")
    code, rows, _ = run(tmp_path, plan, "--plan-only")
    assert [(x["kind"], x["where"]) for x in rows if x["level"] == "error"] == []


def test_internals_stage_needs_a_check_that_runs_its_module_or_folder(tmp_path):
    def found(check):
        plan = changed(work_phase, lambda f: brief(f, "01.1").update(kind="internals", checks=[check]))
        rows = run(tmp_path, plan, "--phase", "01")[1]
        return [(x["level"], x["where"]) for x in rows if x["kind"] == "checks-none"]

    assert found("python -m pytest -q tests/test_limit.py") == [("error", "01.1")]
    assert found("python3 app/") == []
    assert found("python3 -m app") == []
