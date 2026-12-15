"""plan-check: pd.cli.plan_check run in this process on a small rate-limit plan, its variants in tables.

The scripts/plan-check.py wrapper is covered by test_live_commands.py; nothing here starts a Python process.
"""

import contextlib
import copy
import io
import json
import re
import subprocess

import pytest

from pd.cli import plan_check
from pd.data.files import validate
from pd.data.plan import schema
from pd.data.records import brief_hash
from pd.services.plan_check import render_plan

SPEC = "Users must log in. Five failed logins from one address within a minute get 429."
BASIS = {"J": 1, "R": 1, "C": 1, "K": 1, "P": 1, "V": 0, "S": 0}
P1 = "01-rate-limit/"
LOAD_01_2 = ("Load: reasoning 0, span 3, context lines 0, thinking 1, change lines 30; "
             "needs coding:0,comprehension:0,context:0,thinking:1")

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


def stage(title, order, lines, files, provides, uses, tests=()):
    return {"brief": {"revision": 1, "title": title, "kind": "docs", "order": order,
                      "files": [{**x, "lines": lines} for x in files], "provides": provides, "uses": uses, "goal": "g",
                      "context": {"builds_on": [], "code_read": [], "design": []},
                      "behaviour": [], "external_inputs": [], "tests": list(tests), "done_when": ["pytest passes"],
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


def write(root, files=FILES):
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


def run(root, files=FILES, *extra):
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


def kinds(k1, k2, quick=False):
    """01.1 and 01.2 of kinds k1 and k2 (None drops the field), in a work phase or a quick plan."""
    def change(f):
        if quick:
            f["plan.json"]["size"]["verdict"] = "quick"
        else:
            work_phase(f)
        for sid, kind in (("01.1", k1), ("01.2", k2)):
            brief(f, sid).update(kind=kind) if kind else brief(f, sid).pop("kind")
    return change


def work(title, path, uses=(), provides=(), action="create"):
    # estimated over 150 lines, so a phase of one such stage stands for a real phase (small-phase rule)
    s = stage(title, "first", "over 150", [{"path": path, "action": action, "role": "r"}], list(provides), list(uses))
    s["brief"]["kind"] = "internals"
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
        brief(f, "01.1")["kind"], brief(f, "01.2")["kind"] = "skeleton+interfaces", "internals"
        brief(f, "01.2")["files"] = [{**x, "lines": "over 150"} for x in brief(f, "01.2")["files"]]
        for sid, s in stages.items():
            f[f"{sid[:2]}-p/phase.json"] = PHASE
            f[f"{sid[:2]}-p/{sid}.json"] = s
    return change


def deps(depends, uses):
    return phased({"01": [], "02": depends, "03": ["01", "02"]},
                  {"02.1": work("two", "app/two.py", uses), "03.1": docs("03.1")})


def scaffold_first(kind, built=False, used_by=("01.2",), first_lines="30-150"):
    """A work phase whose 01.1 of kind provides scaffold to an internals 01.2."""
    def change(f):
        work_phase(f)
        contract = {"kind": "function", "name": "scaffold", "shape": "scaffold(path, size) -> None",
                    "used_by": list(used_by)}
        brief(f, "01.1").update(kind=kind, provides=[contract],
                                files=[{"path": "app/a.py", "action": "create", "role": "r", "lines": first_lines}])
        brief(f, "01.2").update(kind="internals", uses=["scaffold"],
                                files=[{"path": "app/a.py", "action": "edit", "role": "r", "lines": "under 30"},
                                       {"path": "tests/test_limit.py", "action": "create", "role": "r",
                                        "lines": "under 30"}])
        f[P1 + "01.1.json"]["record"] = {"commit": "abc1234"} if built else {}
    return change


def small_phase(built):
    def change(f):
        phased({"01": [], "02": [], "03": ["01", "02"]}, {"02.1": work("big", "app/b.py"), "03.1": docs("03.1")})(f)
        for sid in ("01.1", "01.2"):
            brief(f, sid)["files"] = [{**x, "lines": "under 30"} for x in brief(f, sid)["files"]]
            f[f"{P1}{sid}.json"]["record"] = {"commit": "abc1234"} if built else {}
    return change


def split_stage(f):
    """01.2 integrates after an internals 01.3 that fills 01.1's scaffold."""
    kinds("skeleton+interfaces", "integration")(f)
    brief(f, "01.2")["order"] = "after 01.3"
    f[P1 + "01.3.json"] = stage("fill the limiter", "after 01.1", "30-150",
                                [{"path": "app/ratelimit.py", "action": "edit", "role": "check_rate counts"}], [],
                                ["check_rate"])
    brief(f, "01.3")["kind"] = "internals"


def suite_check(f):
    f["build.json"] = {"instructions": [], "subject_suffix": "", "trailers": [], "suite": "python -m pytest -q"}
    brief(f, "01.2")["checks"] = ["python -m pytest -q tests/test_limit.py", "python -m pytest -q"]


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


def cite(where, shows, fact="f"):
    return {"where": where, "shows": shows, "fact": fact}


DROPPED = {"schema", "order", "ref"}
NO_DOCS = lambda f: f["plan.json"]["phases"][0].update(kind="work")

# --- errors: (id, change, flags, error kinds expected, rendering blocked) -------------------------------------------
ERRORS = [
    ("unknown use", append("01.2", "uses", "check_limit"), (), {"ref"}, False),
    ("existing twice", lambda f: f["plan.json"]["existing"].append({**PLAN["existing"][0], "name": "check_rate"}),
     (), {"registry"}, False),
    ("existing and provided", lambda f: f["plan.json"]["phases"][0].update(
        provides=[{"kind": "function", "name": "login", "shape": "login() -> Response", "used_by": []}]), (), {"existing"}, False),
    ("quote not in spec",
     lambda f: f["plan.json"]["outcomes"][0]["sources"][0].update(quote="Ten failed logins"), (), {"quote"}, False),
    ("edited file missing",
     append("01.2", "files", {"path": "app/nope.py", "action": "edit", "role": "r", "lines": "under 30"}),
     (), {"files"}, False),
    ("contract for tests only", lambda f: (brief(f, "01.2")["uses"].remove("check_rate"),
                                           brief(f, "01.1")["provides"][0].update(used_by=["tests/test_limit.py"])),
     (), {"internal"}, False),
    ("order loop", set_("01.1", order="after 01.2"), (), {"order"}, False),
    ("existing path gone", lambda f: f["plan.json"]["existing"][0].update(path="app/gone.py"), (), {"ref"}, False),
    ("decision without reason", lambda f: f["plan.json"]["decisions"][0].pop("reason"), (), {"schema"}, False),
    ("private contract",
     append("01.1", "provides", {"kind": "function", "name": "_prune", "shape": "_prune()", "used_by": []}),
     (), {"internal"}, True),
    ("design quote missing",
     append("01.2", "context", "design", {"doc": "spec", "section": "s", "quote": "Admins skip limits"}),
     (), {"quote"}, True),
    ("cite shows other text", append("01.2", "context", "code_read", STALE), (), {"cite"}, True),
    ("cite past the end", append("01.2", "context", "code_read", cite("app/views.py:9", "x")), (), {"cite"}, True),
    ("note names another phase's decision", lambda f: (
        kinds("interfaces", "internals")(f), foreign_decision(f), f[P1 + "phase.json"]["brief"]["notes"].append("Follows D2.")), (), {"standalone"}, False),
    ("stage id outside its phase", lambda f: f.update({P1 + "02.1.json": f[P1 + "01.2.json"]}), (), {"id"}, True),
    ("use without provider", lambda f: brief(f, "01.1")["provides"].clear(), (), {"ref"}, True),
    ("outcome test without outcome", lambda f: (sixth_listed(f), brief(f, "01.2")["tests"][0].pop("outcome")), (),
     {"tests"}, True),
    # a stage failing its schema is dropped, so 01.2 names a stage and a contract that are gone
    ("brief field unknown", set_("01.1", newer_field=1), (), DROPPED, True),
    ("phase.json not written", lambda f: f.pop(P1 + "phase.json"), (), {"missing"}, True),
    # the example's docs stages then sit in a work phase
    ("no docs phase", NO_DOCS, (), {"phase", "kind"}, False),
    ("no docs phase, outline", NO_DOCS, ("--outline",), {"phase", "kind"}, False),
    ("no docs phase, one phase", NO_DOCS, ("--phase", "01"), {"phase", "kind"}, False),
    ("docs phase not last", lambda f: (
        f["plan.json"]["phases"].append({"phase": "02", "dir": "02-p", "name": "more", "kind": "work",
                                         "depends_on": []}),
        f.update({"02-p/phase.json": PHASE, "02-p/02.1.json": stage(
            "more", "after 01.2", "under 30", [{"path": "app/views.py", "action": "edit", "role": "r"}], [],
            ["login"])})), (), {"phase", "kind", "depends"}, False),
    ("suite as a stage check", suite_check, (), {"checks"}, False),
    ("written test unrun", lambda f: (sixth_listed(f), set_("01.2", checks=["python -m pytest -q tests/test_limit.py::test_other"])(f)),
     (), {"tests"}, False),
    ("written test's file unrun", lambda f: (sixth_listed(f), set_("01.2", checks=["python -m pytest -q tests/test_other.py"])(f)),
     (), {"tests"}, False),
    ("unlisted fixture", lambda f: brief(f, "01.2").update(goal="compare with tests/fixtures/old.json."),
     (), {"fixture"}, False),
    ("stage without kind", kinds("skeleton+interfaces", None), (), {"kind"}, False),
    ("unknown kind", kinds("backend", "integration"), (), DROPPED, False),
    ("skipped level", kinds("skeleton+internals", "integration"), (), DROPPED, False),
    ("docs joined", kinds("integration+docs", "integration"), (), DROPPED, False),
    ("levels backwards", kinds("integration", "internals"), (), {"order"}, False),
    ("internals without a scaffold", scaffold_first("internals"), (), {"layers"}, False),
    ("phase uses an undeclared phase", deps([], ["check_rate"]), (), {"depends"}, False),
    ("phase declares an unused phase", deps(["01"], ["login"]), (), {"depends"}, False),
    ("small phase", small_phase(False), (), {"small-phase"}, False),
]


@pytest.mark.parametrize("change, flags, expected, blocked", [r[1:] for r in ERRORS], ids=[r[0] for r in ERRORS])
def test_errors(tmp_path, change, flags, expected, blocked):
    code, rows, summary = run(tmp_path, changed(change), *flags)
    assert code == 1 and errors(rows) == expected, rows
    assert not blocked or summary["rendered"] == []


# --- passes: (id, change, flags); each checks with no error ---------------------------------------------------------
PASSES = [
    ("example", lambda _: None, ()),
    ("a built stage lists a test", sixth_listed, ()),
    ("outline without phase.json", lambda f: f.pop(P1 + "phase.json"), ("--outline",)),
    ("valid citation", append("01.2", "context", "code_read", cite("app/views.py:1-2", "def login")), ()),
    ("unknown record field", lambda f: f[P1 + "01.1.json"]["record"].update(attempts=[NEWER_ATTEMPT]), ()),
    ("suite with no suite set", lambda f: (suite_check(f), f["build.json"].update(suite="")), ()),
    ("outline with suite and no checks", lambda f: (
        f.update({"build.json": {"instructions": [], "subject_suffix": "", "trailers": [],
                                 "suite": "python -m pytest -q"}}),
        brief(f, "01.1").pop("checks"), brief(f, "01.2").pop("checks")), ("--outline",)),
    ("all levels joined", kinds("skeleton+interfaces+internals", "integration"), ()),
    ("same level twice", kinds("interfaces", "interfaces"), ()),
    ("quick plan without kinds", kinds(None, None, quick=True), ()),
    ("quick plan in any order", kinds("integration", "skeleton", quick=True), ()),
    ("scaffold opens the phase", scaffold_first("skeleton+interfaces"), ()),
    ("built internals stage", scaffold_first("internals", built=True), ()),
    ("built small phase", small_phase(True), ()),
    ("phases declared", deps(["01"], ["check_rate"]), ()),
    ("split stage order", split_stage, ()),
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


def test_record_schema_open_brief_closed():
    # a newer plugin may write record fields this copy does not declare: the strict schema names them, the check
    # above passes them; an unknown brief field is the ERRORS row "brief field unknown"
    newer = changed(lambda f: f[P1 + "01.1.json"]["record"].update(attempts=[NEWER_ATTEMPT]))
    assert validate(newer[P1 + "01.1.json"], schema("stage")) == [("/record/attempts/0", "unknown field 'newer_field'")]


# --- warnings: (id, change, kind, the messages expected, flags) -----------------------------------------------------
WARNINGS = [
    ("code in prose", append("01.2", "behaviour", {"given": "five failures", "when": "a sixth",
                                                   "then": "`if n == 5 return False`"}), "code", None, ()),
    ("whole test file", set_("01.2", checks=["python -m pytest -q tests/test_limit.py"]), "checks-scope",
     ["check runs all of tests/test_limit.py; select the stage's tests with ::name or -k"], ()),
    ("named tests", set_("01.2", checks=["python -m pytest -q tests/test_limit.py::test_sixth tests/test_b.py::test_c"]),
     "checks-scope", [], ()),
    ("tests by -k", set_("01.2", checks=["python -m pytest -q tests/test_limit.py -k 'limit'"]), "checks-scope", [], ()),
    ("other commands", set_("01.2", checks=["python3 scripts/check.py", "test -f src/a.py"]), "checks-scope", [], ()),
    ("small stage", scaffold_first("skeleton+interfaces"), "small-stage", ["01.2"], ()),
    ("small scaffold not flagged", scaffold_first("skeleton+interfaces", used_by=(), first_lines="under 30"),
     "small-stage", ["01.2"], ()),
    ("check of a later stage's file", lambda f: (
        scaffold_first("skeleton+interfaces")(f),
        brief(f, "01.1").update(checks=["grep -q scaffold app/a.py", "grep -q 'run' app/views.py"]),
        brief(f, "01.2")["files"].append({"path": "app/views.py", "action": "edit", "role": "r", "lines": "30-150"})),
     "check-later", ["01.1"], ()),
    ("null pattern beside a cited one", lambda f: (
        brief(f, "01.1").update(load={"pattern": None, "choices": ["algorithm"], "relies_on": [], "semantics": [],
                                      "after_run": False, "retires": []}),
        brief(f, "01.1").pop("model_basis"),
        brief(f, "01.1")["context"]["code_read"].append(cite("app/views.py:1-2", "def login", "the Login pattern"))),
     "load-pattern", ["load.pattern is null but a code_read fact names a pattern; cite the pattern in load.pattern"],
     ()),
]


@pytest.mark.parametrize("change, kind, expected, flags", [r[1:] for r in WARNINGS], ids=[r[0] for r in WARNINGS])
def test_warnings(tmp_path, change, kind, expected, flags):
    code, rows, _ = run(tmp_path, changed(change), *flags)
    assert code == 0, rows
    found = [x for x in rows if x["kind"] == kind]
    assert all(x["level"] == "warning" for x in found), found
    if kind == "check-later":
        assert [x["where"] for x in found] == expected and "app/views.py" in found[0]["msg"], rows
    elif kind == "small-stage":
        assert [x["where"].split("/")[0] for x in found] == expected, rows
    elif expected is None:
        # the example's old-form briefs add load warnings, and its small 01.2 shares check_rate with 01.1
        assert [x["kind"] for x in rows if x["kind"] not in ("load", "small-stage")] == [kind], rows
    else:
        assert [x["msg"] for x in found] == expected, rows


def test_shape_type_outside_existing(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "models.py").write_text("class Limit:\n    pass\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("class Response:\n    pass\n")
    write(tmp_path)
    commit_base(tmp_path)
    shaped = lambda f: brief(f, "01.1")["provides"][0].update(shape="check_rate(addr: str) -> Limit | Response")
    code, rows, _ = run(tmp_path, changed(shaped))
    # Response is defined only in a test file, so only Limit is named
    assert code == 0 and [(x["where"], x["level"], x["msg"]) for x in rows if x["kind"] == "existing-type"] == [
        ("check_rate", "warning", ("check_rate: its shape names Limit, defined in app/models.py; list Limit in "
                                   "plan.json existing so a stage may import its module"))], rows
    listed = lambda f: f["plan.json"]["existing"].append(
        {"kind": "class", "name": "Limit", "shape": "class Limit", "path": "app/models.py:1"})
    assert not [x for x in run(tmp_path, changed(shaped, listed))[1] if x["kind"] == "existing-type"]


def test_written_tests_run_by_checks(tmp_path):
    for covered in ("python -m pytest -q tests/test_limit.py::test_sixth", "python -m pytest -q tests/test_limit.py",
                    "python -m pytest -q tests/test_limit.py -k limit", "python3 scripts/check.py"):
        rows = run(tmp_path, changed(sixth_listed, set_("01.2", checks=[covered])))[1]
        assert not [x for x in rows if "run by none" in x["msg"]], covered
    rows = run(tmp_path, changed(sixth_listed, set_("01.2", checks=["python -m pytest -q tests/test_limit.py::test_other"])))[1]
    assert [x["msg"] for x in rows if "run by none" in x["msg"]] == [
        "tests/test_limit.py::test_sixth (writes) is run by none of the checks"]


# (error id, where, words its message holds)
MESSAGES = [("suite as a stage check", "01.2", ["01.2", "once per phase"]),
            ("small phase", "01", ["merge it into phase 02"]),
            ("phase uses an undeclared phase", "02.1", ["01"])]


@pytest.mark.parametrize("name, where, words", MESSAGES, ids=[m[0] for m in MESSAGES])
def test_error_messages(tmp_path, name, where, words):
    change, _, expected, _ = next(r[1:] for r in ERRORS if r[0] == name)
    bad = [x for x in run(tmp_path, changed(change))[1] if x["level"] == "error"]
    assert [(x["where"], x["kind"]) for x in bad] == [(where, k) for k in expected]
    assert all(w in bad[0]["msg"] for w in words), bad


def test_old_format_is_one_error(tmp_path):
    code, rows, summary = run(tmp_path, changed(lambda f: f["plan.json"].pop("format")))
    assert code == 1 and [(x["kind"], x["level"]) for x in rows] == [("format", "error")]
    assert "plan format 1, current 2 or 3" in rows[0]["msg"] and 'revising.md "Older plans"' in rows[0]["msg"]
    assert summary["rendered"] == []


def test_usage_and_unreadable_spec(tmp_path):
    write(tmp_path)
    assert main([])[0] == 2
    code, _, err = main([tmp_path / "plan", "--repo", tmp_path, "--spec", tmp_path / "nope.md"])
    assert code == 2 and "nope.md" in err


# --- rendering ----------------------------------------------------------------------------------------------------

def test_renders_plan_and_phase(tmp_path):
    decoy = tmp_path / "plan" / ".plan" / "plan.json"
    decoy.parent.mkdir(parents=True)
    decoy.write_text("not json")
    code, rows, summary = run(tmp_path, changed(sixth_listed))
    assert code == 0, rows
    assert sorted(summary["rendered"]) == [P1 + "phase.md", "plan.md"]
    assert "[01 rate limit](01-rate-limit/phase.md)" in (tmp_path / "plan" / "plan.md").read_text()
    md = phase_md(tmp_path)
    for line in ("# Phase 01: rate limit", "## 01.1 limiter", "## 01.2 wire it in",
                 "| 01.2 | g | coding:0,comprehension:0,context:0,thinking:1 | after 01.1 | done |",
                 "writes `tests/test_limit.py::test_sixth` (outcome): the sixth failed login answers 429",
                 "- D1: Counts live in memory. Reason: single process",
                 "- `app/ratelimit.py` (create, 30-150): holds check_rate",
                 "- `app/views.py` (edit, under 30): login calls check_rate", LOAD_01_2):
        assert line in md, line
    # a dot folder beside the phases is no phase: left as it was
    assert [p.name for p in decoy.parent.iterdir()] == ["plan.json"] and decoy.read_text() == "not json"


def test_renders_size_kinds_and_tiers(tmp_path):
    quick = changed(lambda f: f["plan.json"]["size"].update(verdict="quick", evidence=["total 6: one interface part"]))
    assert run(tmp_path, quick)[0] == 0
    assert "## Size\n\nQuick plan:\n- total 6: one interface part" in phase_md(tmp_path)
    assert run(tmp_path, changed(kinds("skeleton+interfaces", "integration")))[0] == 0
    table = {line.split("|")[1].strip(): line for line in phase_md(tmp_path).splitlines() if line.startswith("| 01.")}
    assert "| skeleton+interfaces |" in table["01.1"] and "| integration |" in table["01.2"]
    offered = [{"id": m, "efforts": ["medium", "high"]} for m in ("haiku", "sonnet", "opus")]

    def tiered(f):
        for x in brief(f, "01.2")["files"]:  # a substantive edit, so 01.2 needs comprehension 1
            x["lines"] = "30-150" if x["action"] == "edit" else x["lines"]
        f["models-available.json"] = {"tool": "claude", "subagent_model_choice": "allowed", "models": offered}
    code, rows, summary = run(tmp_path, changed(tiered))
    md = phase_md(tmp_path)
    assert code == 0, rows
    assert "| Stage | Goal | Needs | Tier | Order | Status | Kind |" in md
    assert "| coding:0,comprehension:1,context:0,thinking:1 | sonnet high | after 01.1 |" in md
    assert "\nTiers: 0: 1, 1: 1; estimated build cost: 11\n" in md
    assert "\nTiers: 0: 1, 1: 1; estimated build cost: 11\n" in (tmp_path / "plan" / "plan.md").read_text()
    assert summary["tiers"] == {"0": {"stages": 1, "cost": 1}, "1": {"stages": 1, "cost": 10}}
    assert not [x for x in rows if x["kind"] == "tier-near"], rows
    assert [(x["where"], x["msg"]) for x in rows if x["kind"] == "needs"] == [
        ("01.2", "01.2: comprehension 1 from span 4 = 2 modules + 2 uses"), ("01.2", "01.2: thinking 1 from model_basis")]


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


def test_load_rendered_and_checked(tmp_path):
    def new_form(f):
        brief(f, "01.1")["load"] = {"pattern": {"where": "app/views.py:1-2", "shows": "def login"},
                                    "choices": ["algorithm"], "relies_on": [], "semantics": [], "after_run": False,
                                    "retires": []}
        brief(f, "01.1")["behaviour"] = [{"given": "g", "when": "w", "then": "t", "target": "check_rate"}]
        brief(f, "01.1").pop("model_basis")

    def broken(f):
        new_form(f)
        brief(f, "01.1")["behaviour"].append({"given": "g", "when": "w", "then": "t"})
        brief(f, "01.1")["load"]["relies_on"] = [STALE]
        brief(f, "01.2").pop("model_basis")

    code, rows, _ = run(tmp_path, changed(new_form))
    assert code == 0 and [(x["where"], x["level"]) for x in rows if x["kind"] == "load"] == [("01.2", "warning")], rows
    md = phase_md(tmp_path)
    assert "Load: reasoning 0, span 2, context lines 0, thinking 0, change lines 90; " \
           "needs coding:0,comprehension:0,context:0,thinking:0" in md
    assert "| 01.1 | g | coding:0,comprehension:0,context:0,thinking:0 | first | planned |" in md
    assert LOAD_01_2 in md and "Model basis" not in md and "tier" not in md
    code, rows, _ = run(tmp_path, changed(broken))
    assert code == 1 and sorted((x["where"], x["kind"]) for x in rows if x["level"] == "error") == [
        ("01.1/behaviour/2", "load"), ("01.1/load", "cite"), ("01.2", "load")], rows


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

def test_brief_change_needs_revision(tmp_path):
    built = changed(lambda f: f[P1 + "01.1.json"]["record"].update(revisions={"1": brief_hash(brief(f, "01.1"))}))
    assert run(tmp_path, built)[0] == 0
    edited = copy.deepcopy(built)
    brief(edited, "01.1")["goal"] = "g2"
    code, rows, _ = run(tmp_path, edited)
    assert code == 1 and [x["where"] for x in rows if x["kind"] == "revision"] == ["01.1"], rows
    brief(edited, "01.1")["revision"] = 2
    assert run(tmp_path, edited)[0] == 0
    edited[P1 + "01.1.json"]["record"]["revisions"]["2"] = brief_hash(brief(edited, "01.1"))
    brief(edited, "01.1")["revision"] = 1
    assert "revision" in errors(run(tmp_path, edited)[1])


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


def test_cite_resolves_by_shows(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "limit.py").write_text("import os\n\n\n\n\n\n\n\nLIMIT = 5\n")
    kept = [cite("app/limit.py:1", "LIMIT = 5", "shifted down"), cite("app/limit.py:1", "def login", "in a sibling")]
    lost = [cite("app/limit.py:9", "def gone"), cite("app/missing.py:1", "def missing")]
    assert run(tmp_path, changed(lambda f: brief(f, "01.2")["context"]["code_read"].extend(kept)))[0] == 0
    code, rows, _ = run(tmp_path, changed(lambda f: brief(f, "01.2")["context"]["code_read"].extend(kept + lost)))
    assert code == 1 and [x["msg"] for x in rows if x["kind"] == "cite"] == [
        "app/limit.py:9 does not show 'def gone'; copy shows exactly from the cited lines, one run of their words", "app/missing.py: no such file"], rows


def test_load_measured_in_repo_option(tmp_path):
    # a plan kept outside the repository it plans for is measured in --repo, not in the plan folder's repository
    code = tmp_path / "code"
    (code / "app").mkdir(parents=True)
    (code / "app" / "views.py").write_text("def login():\n    return render()\n" + "pass\n" * 1000)
    commit_base(code)
    status, rows, _ = run(tmp_path, FILES, "--repo", code)
    assert status == 0 and "context lines 1002" in phase_md(tmp_path), rows


def test_tests_of_edited_scripts(tmp_path):
    def found(*files, checks=(), done=False, kind="script-tests", lines="under 30"):
        def change(f):
            brief(f, "01.2").update(files=[{"path": p, "action": a, "role": "r", "lines": lines} for p, a in files])
            brief(f, "01.2")["checks"] += list(checks)
            f[P1 + "01.2.json"]["record"].update({"commit": "abc1234"} if done else {})
        code, rows, _ = run(tmp_path, changed(change))
        msgs = [x["msg"] for x in rows if x["kind"] == kind]
        assert code == (kind != "script-tests" and bool(msgs)), rows
        return msgs
    for name, text in {"scripts/tool.py": "", "tests/test_tool.py": "import tool.py", "tests/test_more.py": "tool.py",
                       "tests/test_none.py": "", "tests/test_ignored.py": "tool.py", ".gitignore": "test_ignored.py"}.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    assert found(("scripts/tool.py", "edit")) == []  # not a repository: nothing is tracked
    commit_base(tmp_path)
    (tmp_path / "tests" / "test_untracked.py").write_text("tool.py")
    assert found(("scripts/tool.py", "edit")) == [
        "tests/test_more.py, tests/test_tool.py mention an edited file; add them to files or checks"]
    assert found(("scripts/tool.py", "edit"), ("tests/test_tool.py", "edit"),
                 checks=["python -m pytest -q tests/test_more.py -k tool"]) == []
    assert found(("lib/tool.py", "create")) == []
    assert found(("tests/test_tool.py", "edit")) == []
    assert found(("scripts/tool.py", "edit"), done=True) == []
    # a stage that deletes or rewrites a module breaks the tests reading it: an error, not a warning
    removed = ["tests/test_more.py, tests/test_tool.py mention a file it deletes or rewrites; add them to files or checks"]
    assert found(("scripts/tool.py", "delete"), kind="script-tests-removed") == removed
    assert found(("scripts/tool.py", "edit"), kind="script-tests-removed", lines="over 150") == removed


def test_check_rules(tmp_path):
    def found(rules, checks=(), done=False):
        def change(f):
            f["build.json"] = {"instructions": [], "subject_suffix": "", "trailers": [], "suite": "",
                               "check_rules": rules}
            brief(f, "01.2")["checks"] += list(checks)
            f[P1 + "01.2.json"]["record"].update({"commit": "abc1234"} if done else {})
        code, rows, _ = run(tmp_path, changed(change))
        return code, [(x["file"], x["kind"]) for x in rows if x["level"] == "error"]
    rule = [{"files": "app/views.py", "tests": "tests/test_views.py"}]
    assert found(rule) == (1, [(P1 + "01.2.json", "checks")])
    assert found(rule, ["python -m pytest -q tests/test_views.py"]) == (0, [])
    assert found(rule, done=True) == (0, [])
    assert found([{"files": "app/ratelimit.py", "tests": "tests/test_views.py"}]) == (1, [(P1 + "01.1.json", "checks")])
    assert found([{"files": "app/*.py"}]) == (1, [("plan/build.json", "settings")])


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


def test_stage_over_budget(tmp_path):
    # edits weigh 5 + 2 + 2 + 0.5, the create 2.5: 12, the budget; one more small create (0.25) tips it over
    files = [{"path": "app/views.py", "action": "edit", "role": "r", "lines": "over 150"},
             {"path": "app/forms.py", "action": "edit", "role": "r", "lines": "30-150"},
             {"path": "app/models.py", "action": "edit", "role": "r", "lines": "30-150"},
             {"path": "app/urls.py", "action": "edit", "role": "r", "lines": "under 30"},
             {"path": "app/ratelimit.py", "action": "create", "role": "r", "lines": "over 150"}]
    more = {"path": "tests/test_limit.py", "action": "create", "role": "r", "lines": "under 30"}
    (tmp_path / "app").mkdir()
    for name in ("forms.py", "models.py", "urls.py"):
        (tmp_path / "app" / name).write_text("")

    def sizes(extra, *flags):
        _, rows, summary = run(tmp_path, changed(set_("01.2", files=files + extra)), *flags)
        return [x for x in rows if x["kind"] == "size"], summary
    assert sizes([])[0] == []
    over, summary = sizes([more])
    assert [(x["level"], x["where"]) for x in over] == [("error", "01.2")]
    assert "12.25" in over[0]["msg"] and "budget 12" in over[0]["msg"] and "split" in over[0]["msg"]
    assert P1 + "phase.md" not in summary["rendered"]
    assert len(sizes([more], "--outline")[0]) == 1


def test_over_limit_reported(tmp_path):
    (tmp_path / "app").mkdir()
    body = "".join(f"    x{i} = {i}\n" for i in range(39))
    pad = "".join(f"P{i} = {i}\n" for i in range(620 - 43))
    calls = "".join(f"print({i})\n" for i in range(26))
    (tmp_path / "app" / "legacy.py").write_text(f"{calls}def slow():\n{body}    return x0\n\n\n{pad}")
    legacy = append("01.2", "files", {"path": "app/legacy.py", "action": "edit", "role": "r", "lines": "under 30"})
    code, rows, _ = run(tmp_path, changed(legacy))
    assert code == 0 and {x["msg"] for x in rows if x["kind"] == "over-limit" and x["where"] == "01.2/files"} == {
        "app/legacy.py:slow statements 40/25 before the stage", "app/legacy.py file_lines 646/500 before the stage",
        "app/legacy.py:<module> statements 26/25 before the stage"}
    allow = [{"where": "app/legacy.py:slow", "metric": "statements", "value": 40, "why": "w",
              "cites": {"where": "app/views.py:1", "shows": "def login"}},
             {"where": "app/legacy.py:<module>", "metric": "statements", "value": 26, "why": "w",
              "cites": {"where": "app/views.py:1", "shows": "def login"}},
             {"where": "app/legacy.py", "metric": "file_lines", "value": 646, "why": "w",
              "cites": {"where": "app/views.py:1", "shows": "def nowhere"}}]
    code, rows, _ = run(tmp_path, changed(legacy, set_("01.2", allow=allow)))
    assert not [x for x in rows if x["kind"] == "over-limit"], rows
    assert code == 1 and [(x["where"], x["level"]) for x in rows if x["kind"] == "cite"] == [
        ("01.2/allow/2", "error")], rows
    (tmp_path / ".phased-delivery").mkdir()
    (tmp_path / ".phased-delivery" / "helpers.json").write_text(json.dumps({"limits": {"lines": 9}}))
    code, rows, summary = run(tmp_path, changed(legacy))
    bad = [x for x in rows if x["kind"] == "settings"]
    assert code == 1 and summary["errors"] == 1 and len(bad) == 1, rows
    assert bad[0]["file"] == ".phased-delivery/helpers.json" and "limits.lines" in bad[0]["msg"], rows


def test_quick_limits():
    from pd.rules.plan_checks import _quick
    phases = [{"phase": "01", "dir": "01-a", "kind": "work"}, {"phase": "02", "dir": "02-b", "kind": "work"},
              {"phase": "03", "dir": "03-d", "kind": "docs"}]
    stages = {f"01.{i}": {"phase": "01"} for i in range(1, 5)} | {"03.1": {"phase": "03"}, "03.2": {"phase": "03"},
                                                                   "03.3": {"phase": "03"}, "03.4": {"phase": "03"}}
    found = _quick({"phases": phases}, stages)
    assert [(x["file"], x["where"], x["kind"]) for x in found] == [
        ("plan.json", "phases", "phase"), ("01-a/phase.json", "01", "stages")]
    assert _quick({"phases": [phases[0], phases[2]]}, {k: v for k, v in stages.items() if k != "01.4"}) == []


def test_unbuilt_stage_listing_tests_is_refused(tmp_path):
    code, rows, _ = run(tmp_path, changed(lambda f: brief(f, "01.2")["tests"].append(dict(SIXTH))))
    assert code != 0
    assert [(x["where"], x["kind"]) for x in rows if x["level"] == "error"] == [("01.2", "tests")]
    assert run(tmp_path, changed(sixth_listed))[0] == 0
