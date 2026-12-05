import copy
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

from pd.data.files import validate
from pd.data.plan import schema
from pd.data.records import brief_hash
from pd.services.pack import PACK_CAP, pack
from pd.services.packet import packet

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "plan-check.py"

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
    "phases": [{"phase": "01", "dir": "01-rate-limit", "name": "rate limit", "kind": "docs",
                "depends_on": []}],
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
                            [], ["check_rate", "login"],
                            [{"test": "tests/test_limit.py::test_sixth", "kind": "outcome", "action": "writes",
                              "proves": "p", "outcome": "O1"}]),
}


def brief(f, sid):
    return f[f"{P1}{sid}.json"]["brief"]


def changed(change):
    f = copy.deepcopy(FILES)
    change(f)
    return f


def run(tmp_path, files=FILES, *extra):
    (tmp_path / "app").mkdir(exist_ok=True)
    (tmp_path / "app" / "views.py").write_text("def login():\n    return render()\n")
    (tmp_path / "spec.md").write_text(SPEC)
    for name, data in files.items():
        path = tmp_path / "plan" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
    p = subprocess.run([sys.executable, SCRIPT, str(tmp_path / "plan"), "--repo", str(tmp_path),
                        "--spec", str(tmp_path / "spec.md"), *extra], capture_output=True, text=True)
    rows = [json.loads(x) for x in p.stdout.splitlines()]
    return p.returncode, rows[:-1], rows[-1]["summary"]


def kinds(rows):
    return {x["kind"] for x in rows if x["level"] == "error"}


def test_renders_layout(tmp_path):
    decoy = tmp_path / "plan" / ".plan" / "plan.json"
    decoy.parent.mkdir(parents=True)
    decoy.write_text("not json")
    code, rows, summary = run(tmp_path)
    assert code == 0, rows
    assert sorted(summary["rendered"]) == [P1 + "phase.md", "plan.md"]
    assert "[01 rate limit](01-rate-limit/phase.md)" in (tmp_path / "plan" / "plan.md").read_text()
    md = (tmp_path / "plan" / P1 / "phase.md").read_text()
    assert "# Phase 01: rate limit" in md
    assert "## 01.1 limiter" in md and "## 01.2 wire it in" in md
    assert "| 01.2 | g | coding:0,comprehension:0,context:0,thinking:1 | after 01.1 | planned |" in md
    assert "writes `tests/test_limit.py::test_sixth` (outcome): the sixth failed login answers 429" in md
    assert "- Counts live in memory. Reason: single process" in md
    assert "Load: reasoning 0, span 3, context lines 0, thinking 1, change lines 30; needs coding:0,comprehension:0,context:0,thinking:1" in md
    assert [p.name for p in decoy.parent.iterdir()] == ["plan.json"] and decoy.read_text() == "not json"


def test_format_two_renders(tmp_path):
    code, rows, _ = run(tmp_path)
    assert code == 0, rows
    md = (tmp_path / "plan" / P1 / "phase.md").read_text()
    assert "- `app/ratelimit.py` (create, 30-150): holds check_rate" in md
    assert "- `app/views.py` (edit, under 30): login calls check_rate" in md
    assert "Load: reasoning 0, span 3, context lines 0, thinking 1, change lines 30; needs coding:0,comprehension:0,context:0,thinking:1" in md


def test_old_format_one_error(tmp_path):
    files = changed(lambda f: f["plan.json"].pop("format"))
    code, rows, summary = run(tmp_path, files)
    assert code == 1
    assert [(x["kind"], x["level"]) for x in rows] == [("format", "error")]
    assert "plan format 1, current 2" in rows[0]["msg"] and 'revising.md "Older plans"' in rows[0]["msg"]
    assert summary["rendered"] == []


def test_outline_only_skips_phase_json(tmp_path):
    files = changed(lambda f: f.pop(P1 + "phase.json"))
    code, rows, summary = run(tmp_path, files, "--outline")
    assert code == 0 and summary["rendered"] == [], rows


@pytest.mark.parametrize("change, kind", [
    (lambda f: brief(f, "01.2")["uses"].append("check_limit"), "ref"),
    (lambda f: f["plan.json"]["existing"].append({**PLAN["existing"][0], "name": "check_rate"}), "registry"),
    (lambda f: brief(f, "01.2")["tests"].clear(), "coverage"),
    (lambda f: f["plan.json"]["outcomes"][0]["sources"][0].update(quote="Ten failed logins"), "quote"),
    (lambda f: brief(f, "01.2")["files"].append({"path": "app/nope.py", "action": "edit", "role": "r",
                                                 "lines": "under 30"}), "files"),
    (lambda f: (brief(f, "01.2")["uses"].remove("check_rate"),
                brief(f, "01.1")["provides"][0].update(used_by=["tests/test_limit.py"])), "internal"),
    (lambda f: brief(f, "01.1").update(order="after 01.2"), "order"),
    (lambda f: f["plan.json"]["existing"][0].update(path="app/gone.py"), "ref"),
    (lambda f: f["plan.json"]["decisions"][0].pop("reason"), "schema"),
])
def test_plan_errors(tmp_path, change, kind):
    code, rows, _ = run(tmp_path, changed(change))
    assert code == 1
    assert kind in kinds(rows), rows


def test_unknown_record_field_ignored(tmp_path):
    # a newer plugin snapshot may write record fields this copy does not declare
    attempt = {"revision": 1, "n": 1, "fix": False, "tool": "claude-code", "model": "opus", "effort": "high", "exit": 0,
               "tokens": None, "cost": None, "cap": None, "tool_calls": None, "premium": False, "result": "accepted",
               "why": "", "commit": "abc", "newer_field": 1}
    newer = changed(lambda f: f[P1 + "01.1.json"]["record"].update(attempts=[attempt]))
    stage_file = newer[P1 + "01.1.json"]
    assert validate(stage_file, schema("stage")) == \
        [("/record/attempts/0", "unknown field 'newer_field'")]
    code, rows, _ = run(tmp_path, newer)
    assert code == 0 and not [x for x in rows if x["level"] == "error"], rows
    brief(newer, "01.1")["newer_field"] = 1
    code, rows, _ = run(tmp_path, newer)
    assert code == 1 and "schema" in kinds(rows), rows


@pytest.mark.parametrize("change, kind", [
    (lambda f: brief(f, "01.1")["provides"].append({"kind": "function", "name": "_prune", "shape": "_prune()",
                                                    "used_by": []}), "internal"),
    (lambda f: brief(f, "01.2")["context"]["design"].append({"doc": "spec", "section": "s",
                                                             "quote": "Admins skip limits"}), "quote"),
    (lambda f: brief(f, "01.2")["context"]["code_read"].append({"where": "app/views.py:1", "shows": "def logout",
                                                                "fact": "f"}), "cite"),
    (lambda f: brief(f, "01.2")["context"]["code_read"].append({"where": "app/views.py:9", "shows": "x",
                                                                "fact": "f"}), "cite"),
    (lambda f: f[P1 + "phase.json"]["brief"]["notes"].append("Follows D1."), "standalone"),
    (lambda f: f.update({P1 + "02.1.json": f[P1 + "01.2.json"]}), "id"),
    (lambda f: brief(f, "01.1")["provides"].clear(), "ref"),
    (lambda f: brief(f, "01.2")["tests"][0].pop("outcome"), "tests"),
])
def test_phase_errors_block_rendering(tmp_path, change, kind):
    code, rows, summary = run(tmp_path, changed(change))
    assert code == 1
    assert kind in kinds(rows), rows
    assert summary["rendered"] == []


def test_code_in_prose_is_a_warning(tmp_path):
    files = changed(lambda f: brief(f, "01.2")["behaviour"].append(
        {"given": "five failures", "when": "a sixth", "then": "`if n == 5 return False`"}))
    code, rows, summary = run(tmp_path, files)
    assert code == 0
    # the fixture's old-form briefs add load warnings, and its small 01.2 shares check_rate with 01.1
    assert [(x["kind"], x["level"]) for x in rows if x["kind"] not in ("load", "small-stage")] == [("code", "warning")]


def test_valid_citation_passes(tmp_path):
    files = changed(lambda f: brief(f, "01.2")["context"]["code_read"].append(
        {"where": "app/views.py:1-2", "shows": "def login", "fact": "the login view"}))
    assert run(tmp_path, files)[0] == 0


def test_quick_plan_renders_size(tmp_path):
    files = changed(lambda f: f["plan.json"]["size"].update(verdict="quick", evidence=["total 6: one interface part"]))
    code, rows, _ = run(tmp_path, files)
    assert code == 0, rows
    assert "## Size\n\nQuick plan:\n- total 6: one interface part" in (tmp_path / "plan" / P1 / "phase.md").read_text()


def test_brief_change_needs_revision(tmp_path):
    # build-check.py writes `revisions` only from phase 03, so the record is written by hand here
    built = changed(lambda f: f[P1 + "01.1.json"]["record"].update(
        revisions={"1": brief_hash(brief(f, "01.1"))}))
    assert run(tmp_path, built)[0] == 0
    edited = copy.deepcopy(built)
    brief(edited, "01.1")["goal"] = "g2"
    code, rows, _ = run(tmp_path, edited)
    assert code == 1 and [x["where"] for x in rows if x["kind"] == "revision"] == ["01.1"], rows
    raised = copy.deepcopy(edited)
    brief(raised, "01.1")["revision"] = 2
    assert run(tmp_path, raised)[0] == 0
    lowered = copy.deepcopy(raised)
    lowered[P1 + "01.1.json"]["record"]["revisions"]["2"] = brief_hash(brief(raised, "01.1"))
    brief(lowered, "01.1")["revision"] = 1
    assert "revision" in kinds(run(tmp_path, lowered)[1])


STALE = {"where": "app/views.py:1", "shows": "def logout", "fact": "f"}


def test_plan_needs_one_final_docs_phase(tmp_path):
    def docs_first(f):
        f["plan.json"]["phases"].append({"phase": "02", "dir": "02-more", "name": "more", "kind": "work",
                                          "depends_on": []})
        f["02-more/phase.json"] = PHASE
        f["02-more/02.1.json"] = stage("more", "after 01.2", "under 30",
                                       [{"path": "app/views.py", "action": "edit", "role": "r"}], [], ["login"])

    def phase_error(rows):
        return [x for x in rows if (x["file"], x["where"], x["kind"]) == ("plan.json", "phases", "phase")]

    assert run(tmp_path)[0] == 0
    no_docs = changed(lambda f: f["plan.json"]["phases"][0].update(kind="work"))
    for flags in ([], ["--outline"], ["--phase", "01"]):
        code, rows, _ = run(tmp_path, no_docs, *flags)
        assert code == 1 and phase_error(rows), (flags, rows)
    code, rows, _ = run(tmp_path, changed(docs_first))
    assert code == 1 and phase_error(rows), rows


def test_repository_checks_skip_done_stages(tmp_path):
    def change(f):
        f[P1 + "01.1.json"]["record"]["commit"] = "abc1234"
        brief(f, "01.1")["context"]["code_read"].append(STALE)
        brief(f, "01.2")["context"]["code_read"].append(STALE)
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "ratelimit.py").write_text("")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_limit.py").write_text("")
    code, rows, _ = run(tmp_path, changed(change))
    assert code == 1
    assert {(x["where"].split("/")[0], x["kind"]) for x in rows if x["level"] == "error"} == {
        ("01.2", "files"), ("01.2", "cite")}, rows


def test_load_measured_in_repo_option(tmp_path):
    # a plan kept outside the repository it plans for is measured in --repo, not in the plan folder's repository
    code = tmp_path / "code"
    (code / "app").mkdir(parents=True)
    (code / "app" / "views.py").write_text("def login():\n    return render()\n" + "pass\n" * 1000)
    commit_base(code)
    status, rows, _ = run(tmp_path, FILES, "--repo", str(code))
    assert status == 0, rows
    assert "context lines 1002" in (tmp_path / "plan" / P1 / "phase.md").read_text()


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
        brief(f, "01.1")["load"]["relies_on"] = [{"where": "app/views.py:1", "shows": "def logout", "fact": "f"}]
        brief(f, "01.2").pop("model_basis")

    code, rows, _ = run(tmp_path, changed(new_form))
    assert code == 0, rows
    assert [(x["where"], x["level"]) for x in rows if x["kind"] == "load"] == [("01.2", "warning")]
    md = (tmp_path / "plan" / P1 / "phase.md").read_text()
    assert "Load: reasoning 1, span 2, context lines 0, thinking 0, change lines 90; " \
           "needs coding:1,comprehension:0,context:0,thinking:0" in md
    assert "| 01.1 | g | coding:1,comprehension:0,context:0,thinking:0 | first | planned |" in md
    assert "Load: reasoning 0, span 3, context lines 0, thinking 1, change lines 30; needs coding:0,comprehension:0,context:0,thinking:1" in md and "Model basis" not in md and "tier" not in md
    code, rows, _ = run(tmp_path, changed(broken))
    assert code == 1
    assert sorted((x["where"], x["kind"]) for x in rows if x["level"] == "error") == [
        ("01.1/behaviour/2", "load"), ("01.1/load", "cite"), ("01.2", "load")], rows


def test_stage_checks_exclude_suite(tmp_path):
    suite = "python -m pytest -q"
    def change(f):
        f["build.json"] = {"instructions": [], "subject_suffix": "", "trailers": [], "suite": suite}
        brief(f, "01.2")["checks"] = ["python -m pytest -q tests/test_limit.py", suite]
    code, rows, _ = run(tmp_path, changed(change))
    errors = [x for x in rows if x["level"] == "error"]
    assert code == 1 and [(x["where"], x["kind"]) for x in errors] == [("01.2", "checks")], rows
    assert "01.2" in errors[0]["msg"] and "once per phase" in errors[0]["msg"]
    code, rows, _ = run(tmp_path, changed(lambda f: (change(f), f["build.json"].update(suite=""))))
    assert code == 0, rows


def test_whole_file_check_warned(tmp_path):
    def warned(*checks):
        code, rows, _ = run(tmp_path, changed(lambda f: brief(f, "01.2").update(checks=list(checks))))
        assert code == 0, rows
        return [x["msg"] for x in rows if x["kind"] == "checks-scope"]
    assert warned("python -m pytest -q tests/test_limit.py") == [
        "check runs all of tests/test_limit.py; select the stage's tests with ::name or -k"]
    assert warned("python -m pytest -q tests/test_limit.py::test_sixth tests/test_b.py::test_c") == []
    assert warned("python -m pytest -q tests/test_limit.py -k 'limit'") == []
    assert warned("python3 scripts/check.py", "test -f src/a.py") == []


def test_written_test_run_by_a_check(tmp_path):
    """A test the stage writes (01.2 writes tests/test_limit.py::test_sixth) must be run by one of its pytest
    checks."""
    def unrun(*checks):
        code, rows, _ = run(tmp_path, changed(lambda f: brief(f, "01.2").update(checks=list(checks))))
        return code, [x["msg"] for x in rows if "run by none" in x["msg"]]
    assert unrun("python -m pytest -q tests/test_limit.py::test_other") == (
        1, ["tests/test_limit.py::test_sixth (writes) is run by none of the checks"])
    assert unrun("python -m pytest -q tests/test_other.py")[1] != []
    for covered in ("python -m pytest -q tests/test_limit.py::test_sixth", "python -m pytest -q tests/test_limit.py",
                    "python -m pytest -q tests/test_limit.py -k limit", "python3 scripts/check.py"):
        assert unrun(covered)[1] == [], covered


def test_script_tests_warned(tmp_path):
    def warned(*files, checks=(), done=False, kind="script-tests", lines="under 30"):
        def change(f):
            brief(f, "01.2").update(files=[{"path": p, "action": a, "role": "r", "lines": lines} for p, a in files])
            brief(f, "01.2")["checks"] += list(checks)
            f[P1 + "01.2.json"]["record"].update({"commit": "abc1234"} if done else {})
        code, rows, _ = run(tmp_path, changed(change))
        found = [x["msg"] for x in rows if x["kind"] == kind]
        assert code == (kind != "script-tests" and bool(found)), rows
        return found
    for name, text in {"scripts/tool.py": "", "tests/test_tool.py": "import tool.py", "tests/test_more.py": "tool.py",
                       "tests/test_none.py": "", "tests/test_ignored.py": "tool.py", ".gitignore": "test_ignored.py"}.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    assert warned(("scripts/tool.py", "edit")) == []
    commit_base(tmp_path)
    (tmp_path / "tests" / "test_untracked.py").write_text("tool.py")
    assert warned(("scripts/tool.py", "edit")) == [
        "tests/test_more.py, tests/test_tool.py mention an edited file; add them to files or checks"]
    assert warned(("scripts/tool.py", "edit"), ("tests/test_tool.py", "edit"),
                  checks=["python -m pytest -q tests/test_more.py -k tool"]) == []
    assert warned(("lib/tool.py", "create")) == []
    assert warned(("tests/test_tool.py", "edit")) == []
    assert warned(("scripts/tool.py", "edit"), done=True) == []
    # a stage that deletes or rewrites a module breaks the tests reading it: an error, not a warning
    removed = ["tests/test_more.py, tests/test_tool.py mention a file it deletes or rewrites; add them to files or checks"]
    assert warned(("scripts/tool.py", "delete"), kind="script-tests-removed") == removed
    assert warned(("scripts/tool.py", "edit"), kind="script-tests-removed", lines="over 150") == removed


def test_unlisted_fixture(tmp_path):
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
        files = changed(lambda f: brief(f, "01.2")["done_when"].append(done)) if done else FILES
        code, rows, _ = run(tmp_path, files, "--spec", spec and str(tmp_path / "rules.md"), *extra)
        assert code == 0, rows
        return [x["msg"] for x in rows if x["kind"] == "spec-numbers"]
    table = SPEC + "\n\n| Measured | Limit |\n|---|---|\n| Branches | 10 |\n"
    assert warned(table) == ["the spec's 10 is in no brief's behaviour, tests or done_when"]
    assert warned(table, "a check takes under 100 ms") == ["the spec's 10 is in no brief's behaviour, tests or done_when"]
    assert warned(table, "a function has at most 10 branches") == []
    assert warned(SPEC + " Run `check --max 10`.") == ["the spec's 10 is in no brief's behaviour, tests or done_when"]
    assert warned(SPEC + " At most 10 branches.") == []
    assert warned("") == []
    assert warned(table, None, "--outline") == []


def test_outline_with_suite_and_no_checks(tmp_path):
    # outline stage files have no checks yet; the suite check must not need them
    def change(f):
        f["build.json"] = {"instructions": [], "subject_suffix": "", "trailers": [], "suite": "python -m pytest -q"}
        for sid in ("01.1", "01.2"):
            brief(f, sid).pop("checks")
    code, rows, _ = run(tmp_path, changed(change), "--outline")
    assert code == 0, rows


def test_phase_scopes_repository_checks(tmp_path):
    P2 = "02-more/"

    def change(f):
        f["plan.json"]["phases"][0]["kind"] = "work"
        f["plan.json"]["phases"].append({"phase": "02", "dir": "02-more", "name": "more", "kind": "docs",
                                         "depends_on": ["01"]})
        for sid in ("01.1", "01.2"):
            f[f"{P1}{sid}.json"]["record"]["commit"] = "abc1234"
            brief(f, sid)["kind"] = "internals"
        f[P1 + "phase.json"]["record"]["built"] = "abc1234"
        f[P2 + "phase.json"] = PHASE
        f[P2 + "02.1.json"] = stage("more", "after 01.2", "under 30",
                                    [{"path": "app/views.py", "action": "edit", "role": "r"}], [], ["login"])
        f[P2 + "02.1.json"]["brief"]["context"]["code_read"].append(STALE)
    files = changed(change)
    assert run(tmp_path, files, "--phase", "01")[0] == 0
    code, rows, _ = run(tmp_path, files, "--phase", "02")
    assert code == 1 and kinds(rows) == {"cite"}, rows


def work_phase(f):
    # phase 01 builds code, so a docs phase 02 follows it
    f["plan.json"]["phases"] = [{**f["plan.json"]["phases"][0], "kind": "work"},
                                {"phase": "02", "dir": "02-docs", "name": "docs", "kind": "docs",
                                 "depends_on": ["01"]}]
    f["02-docs/phase.json"] = PHASE
    f["02-docs/02.1.json"] = stage("docs", "after 01.2", "under 30",
                                   [{"path": "app/views.py", "action": "edit", "role": "r"}], [], ["login"])


def with_kinds(*kinds_by_stage, quick=False):
    def change(f):
        if quick:
            f["plan.json"]["size"]["verdict"] = "quick"
        else:
            work_phase(f)
        for sid, kind in zip(("01.1", "01.2"), kinds_by_stage):
            if kind:
                brief(f, sid)["kind"] = kind
            else:
                brief(f, sid).pop("kind")
    return changed(change)


def test_stage_kinds_in_order(tmp_path):
    def errors_at(rows, sid):
        return [x for x in rows if x["level"] == "error" and x["where"].startswith(sid)]

    code, rows, _ = run(tmp_path, with_kinds("skeleton+interfaces", None))
    assert code == 1 and errors_at(rows, "01.2"), rows
    for bad in ("backend", "skeleton+internals", "integration+docs"):
        code, rows, _ = run(tmp_path, with_kinds(bad, "integration"))
        assert code == 1 and "schema" in kinds(rows), (bad, rows)
    code, rows, _ = run(tmp_path, with_kinds("integration", "internals"))
    assert code == 1 and kinds(rows) == {"order"}, rows
    for good in (("skeleton+interfaces+internals", "integration"), ("interfaces", "interfaces")):
        code, rows, _ = run(tmp_path, with_kinds(*good))
        assert code == 0, (good, rows)


def test_quick_plan_kinds_free(tmp_path):
    for quick_kinds in ((None, None), ("integration", "skeleton")):
        code, rows, _ = run(tmp_path, with_kinds(*quick_kinds, quick=True))
        assert code == 0, (quick_kinds, rows)


def test_kind_rendered(tmp_path):
    code, rows, _ = run(tmp_path, with_kinds("skeleton+interfaces", "integration"))
    assert code == 0, rows
    table = {line.split("|")[1].strip(): line
             for line in (tmp_path / "plan" / P1 / "phase.md").read_text().splitlines() if line.startswith("| 01.")}
    assert "| skeleton+interfaces |" in table["01.1"] and "| integration |" in table["01.2"]
    assert "skeleton+interfaces" in packet(str(tmp_path / "plan"), "01.1")
    assert "integration" in packet(str(tmp_path / "plan"), "01.2")


def test_packet_carries_plan_text(tmp_path):
    files = phased({"01": [], "02": ["01"]}, {"02.1": docs("02.1")})
    files["plan.json"]["decisions"].append({"id": "D2", "text": "Docs come last.", "reason": "they describe code",
                                            "phases": ["02"]})
    files[P1 + "phase.json"] = {**PHASE, "brief": {**PHASE["brief"], "notes": ["Keep counts per address."],
                                                   "assumptions": [{"status": "verified", "text": "one process",
                                                                    "evidence": "app/main.py"}]}}
    files["02-p/phase.json"] = {**PHASE, "brief": {**PHASE["brief"], "notes": ["Docs note."]}}
    code, rows, _ = run(tmp_path, files)
    assert code == 0, rows

    def packet(sid):
        p = subprocess.run([sys.executable, SCRIPT, str(tmp_path / "plan"), "--packet", sid],
                           capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        return p.stdout

    one, two = packet("01.2"), packet("02.1")
    for text in (one, two):
        assert "Decisions:\n- D1: Counts live in memory. Reason: single process\n" \
               "- D2: Docs come last. Reason: they describe code\n" in text
    assert "Assumptions:\n- Verified: one process (app/main.py)\n" in one
    assert "Notes:\n- Keep counts per address.\n" in one and "Docs note." not in one
    assert "Outcomes:\n- O1 the sixth failed login answers 429 Check: test client posts /login six times\n" in one
    assert one.count("- O1 ") == 1
    assert "writes `tests/test_limit.py::test_sixth` (outcome): the sixth failed login answers 429" \
           "; the test proves: p\n" in one
    assert "Assumptions:\nnone\n" in two and "Notes:\n- Docs note.\n" in two and "Keep counts" not in two
    assert "Outcomes:\n- O1 the sixth failed login answers 429 Check: test client posts /login six times\n" in two


def test_docs_stage_context(tmp_path):
    files = phased({"01": [], "02": ["01"]}, {"02.1": docs("02.1")})
    files["plan.json"]["outcomes"].append({**files["plan.json"]["outcomes"][0], "id": "O2", "observable": "o2"})
    run(tmp_path, files)
    _, base = commit_base(tmp_path)
    plan, repo = tmp_path / "plan", str(tmp_path)
    (plan / P1 / "phase.json").write_text(json.dumps({**PHASE, "record": {"start_commit": base}}))
    (tmp_path / "app" / "views.py").write_text("changed\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "new.md").write_text("new\n")
    two, one = packet(str(plan), "02.1"), packet(str(plan), "01.2")
    assert "\nOutcomes:\n- O1 " in two and "\n- O2 o2 Check: " in two
    assert "\nOutcomes:\n- O1 " in one and "- O2 " not in one
    assert "\nPlan changes:\n- app/views.py\n- docs/new.md\n- plan/01-rate-limit/phase.json\n" \
        in pack(str(plan), ["02.1"], repo, base)
    assert "Plan changes:" not in pack(str(plan), ["01.2"], repo, base)
    (plan / P1 / "phase.json").write_text(json.dumps({**PHASE, "record": {"start_commit": "0" * 40}}))
    with pytest.raises(ValueError, match=f"^git diff {'0' * 40}:"):
        pack(str(plan), ["02.1"], repo, base)


def test_packet_shows_check_times(tmp_path):
    def change(f):
        brief(f, "01.1")["checks"] = ["true"]
        brief(f, "01.2")["checks"] = ["true", "false"]
    run(tmp_path, changed(change))
    commit_base(tmp_path)
    build_check = [sys.executable, str(SCRIPT.parent / "build-check.py")]
    phase = str(tmp_path / "plan" / P1)
    for args in (["start", phase], ["record", phase, "01.1", "--tool", "claude-code", "--model", "opus",
                                    "--effort", "high", "--exit", "0", "--tokens", "1", "--cost", "0"]):
        p = subprocess.run(build_check + args + ["--repo", str(tmp_path)], capture_output=True, text=True)
        assert p.returncode == 0, p.stdout + p.stderr
    recorded = json.loads((tmp_path / "plan" / P1 / "01.1.json").read_text())["record"]["attempts"][-1]["checks"]
    text = packet(str(tmp_path / "plan"), "01.2")
    assert f"\nCheck times:\n- true: {recorded[0]['seconds']} s\n- false: not yet run\n" in text


def test_pack_finds_moved_citations(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "limit.py").write_text("LIMIT = 5\n\n\ndef check_rate(addr):\n    return counts[addr] < LIMIT\n")
    (tmp_path / "app" / "views.py").write_text("def login():\n    return check_rate()\n")
    files = changed(lambda f: brief(f, "01.2")["context"]["code_read"].extend([
        {"where": "app/limit.py:3-5", "shows": "def check_rate", "fact": "the limiter"},
        {"where": "app/limit.py:1", "shows": "LIMIT = 5", "fact": "the limit"},
        {"where": "app/views.py:1-2", "shows": "def login", "fact": "the view"}]))
    code, rows, _ = run(tmp_path, files)
    assert code == 0, rows
    _, base = commit_base(tmp_path)
    # an earlier stage moved check_rate down and dropped LIMIT
    (tmp_path / "app" / "limit.py").write_text("import os\nimport sys\nimport time\n\n\nWINDOW = 60\n\n\n"
                                               "def other():\n    pass\n\n\ndef check_rate(addr):\n"
                                               "    return counts[addr] < 5\n")
    # and moved login down one line, still inside its cited window
    (tmp_path / "app" / "views.py").write_text("import os\ndef login():\n    return check_rate()\n\n\n\n\nEND = 1\n")
    p = subprocess.run([sys.executable, SCRIPT, str(tmp_path / "plan"), "--pack", "01.2", "--base", base,
                        "--repo", str(tmp_path)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    # LIMIT is gone from the work tree, so the base's line shows
    assert "Not found:\nnone\n" in p.stdout
    assert f"### app/limit.py:1-4 as of {base} (changed by this phase)\n1: LIMIT = 5\n" in p.stdout
    assert "### app/limit.py:9-14\n9: def other():\n" in p.stdout
    assert "13: def check_rate(addr):\n14:     return counts[addr] < 5\n" in p.stdout
    assert "### app/views.py:1-6\n1: import os\n2: def login():\n" in p.stdout
    changes = p.stdout.split(f"Changes since {base}:\n")[1]
    assert changes.startswith("diff --git a/app/limit.py") and "+def other():\n" in changes


def test_pack_relocates_citations(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "limit.py").write_text("LIMIT = 5\n\n\ndef check_rate(addr):\n    return counts[addr] < LIMIT\n")
    (tmp_path / "app" / "views.py").write_text("def login():\n    return check_rate()\n")
    files = changed(lambda f: brief(f, "01.2")["context"]["code_read"].extend([
        {"where": "app/limit.py:4-5", "shows": "def check_rate", "fact": "the limiter"},
        {"where": "app/limit.py:1", "shows": "LIMIT = 5", "fact": "the limit"}]))
    assert run(tmp_path, files)[0] == 0
    _, base = commit_base(tmp_path)
    # an earlier stage moved check_rate to a sibling file and rewrote LIMIT
    (tmp_path / "app" / "limit.py").write_text("LIMIT = 10\n")
    (tmp_path / "app" / "rate.py").write_text("from app.limit import LIMIT\n\n\ndef check_rate(addr):\n"
                                              "    return counts[addr] < LIMIT\n")
    p = subprocess.run([sys.executable, SCRIPT, str(tmp_path / "plan"), "--pack", "01.2", "--base", base,
                        "--repo", str(tmp_path)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "Not found:\nnone\n" in p.stdout
    assert "### app/rate.py:1-5\n1: from app.limit import LIMIT\n" in p.stdout
    assert f"### app/limit.py:1-4 as of {base} (changed by this phase)\n1: LIMIT = 5\n" in p.stdout
    assert "### app/limit.py:1-1\n" not in p.stdout


def test_relocate_rewrites_moved_citations(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "limit.py").write_text("LIMIT = 5\nCOUNT = 0\n\ndef check_rate(addr):\n    return counts[addr] < LIMIT\n")
    cite = lambda where, shows: {"where": where, "shows": shows, "fact": "f"}
    cites = [cite("app/limit.py:4-5", "def check_rate"), cite("app/limit.py:1", "LIMIT = 5"),
             cite("app/limit.py:2", "COUNT = 0"), cite("app/views.py:1", "def login")]

    def plan(f):
        brief(f, "01.2")["context"]["code_read"] = cites
        brief(f, "01.1")["context"]["code_read"] = [cite("app/limit.py:1", "LIMIT = 5")]
        f[f"{P1}01.1.json"]["record"] = {"attempts": [{"n": 1}]}
    run(tmp_path, changed(plan))
    _, base = commit_base(tmp_path)
    before = {n: json.loads((tmp_path / "plan" / P1 / n).read_text()) for n in ("01.1.json", "01.2.json")}
    # an earlier stage moved check_rate to a sibling file, LIMIT down and dropped COUNT
    (tmp_path / "app" / "limit.py").write_text("import os\n\n\n\n\nLIMIT = 5\n")
    (tmp_path / "app" / "rate.py").write_text("from app.limit import LIMIT\n\n\ndef check_rate(addr):\n"
                                              "    return counts[addr] < LIMIT\n")
    p = subprocess.run([sys.executable, SCRIPT, str(tmp_path / "plan"), "--relocate", "01", "--base", base,
                        "--repo", str(tmp_path)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert p.stdout.splitlines() == ["01.2: app/limit.py:4-5 -> app/rate.py:1-5", "01.2: app/limit.py:1 -> app/limit.py:3-6"]
    after = {n: json.loads((tmp_path / "plan" / P1 / n).read_text()) for n in ("01.1.json", "01.2.json")}
    assert after["01.1.json"] == before["01.1.json"]
    expected = copy.deepcopy(before["01.2.json"])
    expected["brief"]["context"]["code_read"][0]["where"] = "app/rate.py:1-5"
    expected["brief"]["context"]["code_read"][1]["where"] = "app/limit.py:3-6"
    assert after["01.2.json"] == expected


def test_relocate_leaves_malformed_where(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "limit.py").write_text("LIMIT = 5\n")

    def plan(f):
        brief(f, "01.2")["context"]["code_read"] = [{"where": "app/limit.py", "shows": "LIMIT = 5", "fact": "f"}]
    run(tmp_path, changed(plan))
    _, base = commit_base(tmp_path)
    before = (tmp_path / "plan" / P1 / "01.2.json").read_text()
    p = subprocess.run([sys.executable, SCRIPT, str(tmp_path / "plan"), "--relocate", "01", "--base", base,
                        "--repo", str(tmp_path)], capture_output=True, text=True)
    assert (p.returncode, p.stdout) == (0, ""), p.stderr
    assert (tmp_path / "plan" / P1 / "01.2.json").read_text() == before


def test_relocate_leaves_pinned_stage(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "limit.py").write_text("LIMIT = 5\n")

    def plan(f):
        brief(f, "01.2")["context"]["code_read"] = [{"where": "app/limit.py:1", "shows": "LIMIT = 5", "fact": "f"}]
        f[f"{P1}01.2.json"]["record"] = {"revisions": {"1": "pinned"}}
    run(tmp_path, changed(plan))
    _, base = commit_base(tmp_path)
    before = (tmp_path / "plan" / P1 / "01.2.json").read_text()
    (tmp_path / "app" / "limit.py").write_text("import os\n\n\n\n\nLIMIT = 5\n")
    p = subprocess.run([sys.executable, SCRIPT, str(tmp_path / "plan"), "--relocate", "01", "--base", base,
                        "--repo", str(tmp_path)], capture_output=True, text=True)
    assert (p.returncode, p.stdout) == (0, ""), p.stderr
    assert (tmp_path / "plan" / P1 / "01.2.json").read_text() == before


def test_cite_resolves_by_shows(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "limit.py").write_text("import os\n\n\n\n\n\n\n\nLIMIT = 5\n")
    kept = [{"where": "app/limit.py:1", "shows": "LIMIT = 5", "fact": "shifted down"},
            {"where": "app/limit.py:1", "shows": "def login", "fact": "moved to a sibling"}]
    code, rows, _ = run(tmp_path, changed(lambda f: brief(f, "01.2")["context"]["code_read"].extend(kept)))
    assert code == 0, rows
    lost = [{"where": "app/limit.py:9", "shows": "def gone", "fact": "lost"},
            {"where": "app/missing.py:1", "shows": "def missing", "fact": "file gone"}]
    code, rows, _ = run(tmp_path, changed(lambda f: brief(f, "01.2")["context"]["code_read"].extend(kept + lost)))
    assert code == 1 and [x["msg"] for x in rows if x["kind"] == "cite"] == [
        "app/limit.py:9 does not show 'def gone'; cite the lines that do", "app/missing.py: no such file"], rows


def test_pack_widens_to_unit(tmp_path):
    (tmp_path / "app").mkdir()
    body = "".join(f"    x{i} = {i}\n" for i in range(18))
    (tmp_path / "app" / "long.py").write_text(f"import os\n\n\ndef long():\n{body}    return x0\n\n\nEND = 1\n")
    lines = "".join(f"line {i}\n" for i in range(7, 16))
    (tmp_path / "app" / "guide.md").write_text(f"# Guide\n\n## One\n```sh\n# not a heading\n```\n{lines}"
                                               "### Sub\n\nsub\n\n## Two\n\nother\n")
    files = changed(lambda f: brief(f, "01.2")["context"]["code_read"].extend([
        {"where": "app/long.py:14", "shows": "x9 = 9", "fact": "a line in the middle of long"},
        {"where": "app/guide.md:11", "shows": "line 11", "fact": "a line of section One"}]))
    code, rows, _ = run(tmp_path, files)
    assert code == 0, rows
    _, base = commit_base(tmp_path)
    p = subprocess.run([sys.executable, SCRIPT, str(tmp_path / "plan"), "--pack", "01.2", "--base", base,
                        "--repo", str(tmp_path)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    # long() runs from its def on line 4 to its return on line 23
    assert "### app/long.py:4-23\n4: def long():\n" in p.stdout
    # One's section holds its ### Sub and ends the line before ## Two; the fenced '#' line is no heading
    assert "23:     return x0\n### app/guide.md:3-19\n3: ## One\n" in p.stdout
    assert "18: sub\n19: \n\nChanges since" in p.stdout


def commit_base(tmp_path):
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "base"]):
        subprocess.run(git + cmd, check=True)
    return git, subprocess.run(git + ["rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()


def test_pack_diff_since_base(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "limit.py").write_text("def check_rate(addr):\n    return True\n")
    (tmp_path / "app" / "other.py").write_text("X = 1\n")
    files = changed(lambda f: brief(f, "01.2")["context"]["code_read"].append(
        {"where": "app/limit.py:1-2", "shows": "def check_rate", "fact": "the limiter"}))
    code, rows, _ = run(tmp_path, files)
    assert code == 0, rows
    git, base = commit_base(tmp_path)
    packed = lambda: pack(str(tmp_path / "plan"), ["01.2"], str(tmp_path), base)
    assert f"Changes since {base}:\nnone\n" in packed()
    # the stage's file changes in a commit, the cited file in the work tree, an unrelated file in both
    (tmp_path / "app" / "views.py").write_text("def login():\n    return check_rate() and render()\n")
    (tmp_path / "app" / "other.py").write_text("X = 2\n")
    subprocess.run(git + ["commit", "-qam", "later"], check=True)
    (tmp_path / "app" / "limit.py").write_text("def check_rate(addr):\n    return False\n")
    (tmp_path / "app" / "other.py").write_text("X = 3\n")
    changes = packed().split(f"Changes since {base}:\n")[1].split("\nLeft out")[0]
    assert "+    return check_rate() and render()\n" in changes and "+    return False\n" in changes
    assert "other.py" not in changes
    with pytest.raises(ValueError, match="nosuchcommit"):
        pack(str(tmp_path / "plan"), ["01.2"], str(tmp_path), "nosuchcommit")


def test_pack_over_cap_lists_left_out(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "big.py").write_text("".join(f"def f{i}():\n    return {i}\n" for i in range(20)))
    (tmp_path / "app" / "small.py").write_text("S = 1\n")
    files = changed(lambda f: brief(f, "01.2")["context"]["code_read"].extend([
        {"where": "app/big.py:1-40", "shows": "def f0", "fact": "big"},
        {"where": "app/small.py:1", "shows": "S = 1", "fact": "small"}]))
    code, rows, _ = run(tmp_path, files)
    assert code == 0, rows
    git, base = commit_base(tmp_path)
    (tmp_path / "app" / "views.py").write_text("def login():\n    return 1\n")
    plan, repo = str(tmp_path / "plan"), str(tmp_path)
    full = pack(plan, ["01.2"], repo, base)
    assert "Left out (over the cap):\nnone\n" in full
    # the largest excerpt is left out first; Definitions, the contracts code is checked against, go last
    definitions = full.split("\nDefinitions:\n")[1].split("\n\nHeadroom:")[0]
    cut = pack(plan, ["01.2"], repo, base, cap=len(full) - 1)
    assert len(cut) < len(full) and f"\nDefinitions:\n{definitions}\n\nHeadroom:" in cut
    assert "### app/big.py" not in cut and "### app/small.py:1-1\n1: S = 1\n" in cut
    assert "Left out (over the cap):\n- `app/big.py:1-40`\n" in cut and "+    return 1\n" in cut
    tiny = pack(plan, ["01.2"], repo, base, cap=50)
    assert f"over the cap; run: git diff {base} -- " in tiny and "diff --git" not in tiny
    assert "- `app/big.py:1-40`\n- `app/small.py:1`\n" in tiny
    assert PACK_CAP == 80000


def test_pack_holds_quoted_sections(tmp_path):
    (tmp_path / "design.md").write_text("# Design\n\n## Measurer\n\nCounts each function.\n\n### Detail\n\n"
                                        "Nested lines stay.\n\n## Other\n\nNot this one.\n")
    measurer = "### design: Measurer\nCounts each function.\n\n### Detail\n\nNested lines stay.\n"

    def change(f):
        f["plan.json"]["docs"] = {"design": "design.md"}
        brief(f, "01.2")["context"]["design"].extend([
            {"doc": "design", "section": "Measurer", "quote": "Counts each function"},
            {"doc": "design", "section": "Measurer", "quote": "Nested lines stay"},
            {"doc": "design", "section": "Nowhere", "quote": "Not this one"}])
        brief(f, "01.2")["context"]["code_read"].append({"where": "app/views.py:1", "shows": "def login", "fact": "f"})
    code, rows, _ = run(tmp_path, changed(change))
    assert code == 0, rows
    _, base = commit_base(tmp_path)
    plan, repo = str(tmp_path / "plan"), str(tmp_path)
    full = pack(plan, ["01.2"], repo, base)
    assert f"\nDesign text:\n{measurer}\nExcerpts:\n" in full and full.count("### design: Measurer") == 1
    assert "Not found:\n- design: Nowhere\n" in full and "Not this one" not in full
    # over the cap Definitions go first, then the design section, while the code excerpt stays
    definitions = full.split("\nDefinitions:\n")[1].split("\n\nHeadroom:")[0]
    cut = pack(plan, ["01.2"], repo, base, cap=len(full) - len(definitions) - 20)
    assert "\nDesign text:\nnone\n" in cut and "### app/views.py:1-2\n" in cut
    assert "Left out (over the cap):\n- `design: Measurer`\n" in cut


def test_pack_holds_test_helpers(tmp_path):
    (tmp_path / "tests").mkdir()
    long = "def long():\n" + "".join(f"    x{i} = {i}\n" for i in range(150))
    (tmp_path / "tests" / "test_x.py").write_text(
        "import pytest\n\n\n@pytest.fixture\ndef repo():\n    return 1\n\n\ndef make(x):\n    return x\n\n\n"
        f"def test_one(repo):\n    assert make(repo)\n\n\n{long}")
    (tmp_path / "tests" / "test_bad.py").write_text("def broken(:\n    pass\n")
    files = changed(lambda f: brief(f, "01.2")["files"].extend(
        {"path": f"tests/{name}", "action": "edit", "role": "r", "lines": "under 30"}
        for name in ("test_x.py", "test_bad.py")))
    code, rows, _ = run(tmp_path, files)
    assert code == 0, rows
    _, base = commit_base(tmp_path)
    excerpts = pack(str(tmp_path / "plan"), ["01.2"], str(tmp_path), base).split("\nExcerpts:\n")[1]
    assert excerpts.startswith("### tests/test_x.py:4-6\n4: @pytest.fixture\n5: def repo():\n6:     return 1\n"
                               "### tests/test_x.py:9-10\n9: def make(x):\n10:     return x\n\nChanges since")
    assert "test_one" not in excerpts and "def long" not in excerpts and "test_bad" not in excerpts


def test_pack_shows_helpers_and_definitions(tmp_path):
    code, rows, _ = run(tmp_path)
    assert code == 0, rows
    body = "".join(f"    x{i} = {i}\n" for i in range(23))
    (tmp_path / "app" / "views.py").write_text(f"import lib.util\n\n\ndef login(a, b=1):\n{body}    return a\n")
    (tmp_path / "app" / "models.py").write_text("class User(Base):\n    pass\n\n\ndef find(name: str) -> User:\n    pass\n")
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / "util.py").write_text("def shared(x, *rest):\n    return x\n")
    (tmp_path / ".phased-delivery").mkdir()
    (tmp_path / ".phased-delivery" / "helpers.json").write_text(json.dumps({"helpers": [
        {"name": "finder", "rules": "look users up with find", "forbid": [],
         "interface": {"where": "app/models.py:5", "shows": "def find"}},
        {"name": "logger", "rules": "log through lib.log", "forbid": []}]}))
    _, base = commit_base(tmp_path)
    plan, repo = str(tmp_path / "plan"), str(tmp_path)
    text = pack(plan, ["01.2"], repo, base)
    assert "\nHelpers:\n- finder: look users up with find\n  app/models.py:2:     pass\n" in text
    assert "  app/models.py:5: def find(name: str) -> User:\n  app/models.py:6:     pass\n" in text
    assert "\n- logger: log through lib.log\n\nDefinitions:\n" in text
    assert ("\nDefinitions:\n- app/models.py:1: class User(Base)\n- app/models.py:5: def find(name: str) -> User\n"
            "- app/views.py:4: def login(a, b=1)\n- lib/util.py:1: def shared(x, *rest)\n\nHeadroom:\n"
            "- app/views.py: file_lines 28/500\n"
            "- app/views.py:4 login: statements 24/25, nesting 0/3, branches 0/10, params 2/5\n\nDesign text:\n") in text
    small = pack(plan, ["01.2"], repo, base, cap=len(text) - 1)
    assert "\nDefinitions:\nomitted (over the cap)\n" in small and "- finder: look users up with find\n" in small
    (tmp_path / ".phased-delivery" / "helpers.json").unlink()
    assert "\nHelpers:\nnone\n" in pack(plan, ["01.2"], repo, base)


def test_over_limit_reported(tmp_path):
    (tmp_path / "app").mkdir()
    body = "".join(f"    x{i} = {i}\n" for i in range(39))
    pad = "".join(f"P{i} = {i}\n" for i in range(620 - 43))
    (tmp_path / "app" / "legacy.py").write_text(f"def slow():\n{body}    return x0\n\n\n{pad}")
    legacy = {"path": "app/legacy.py", "action": "edit", "role": "r", "lines": "under 30"}
    files = changed(lambda f: brief(f, "01.2")["files"].append(legacy))
    code, rows, _ = run(tmp_path, files)
    warned = {x["msg"] for x in rows if x["kind"] == "over-limit" and x["where"] == "01.2/files"}
    assert code == 0 and warned == {"app/legacy.py:slow statements 40/25 before the stage",
                                    "app/legacy.py file_lines 620/500 before the stage"}, rows
    allow = [{"where": "app/legacy.py:slow", "metric": "statements", "value": 40, "why": "w",
              "cites": {"where": "app/views.py:1", "shows": "def login"}},
             {"where": "app/legacy.py", "metric": "file_lines", "value": 620, "why": "w",
              "cites": {"where": "app/views.py:1", "shows": "def nowhere"}}]
    code, rows, _ = run(tmp_path, changed(lambda f: brief(f, "01.2").update(
        files=[*brief(f, "01.2")["files"], legacy], allow=allow)))
    assert not [x for x in rows if x["kind"] == "over-limit"], rows
    assert code == 1 and [(x["where"], x["level"]) for x in rows if x["kind"] == "cite"] == [
        ("01.2/allow/1", "error")], rows
    _, base = commit_base(tmp_path)
    text = pack(str(tmp_path / "plan"), ["01.2"], str(tmp_path), base)
    assert "\nHeadroom:\n- app/legacy.py: file_lines 620/500\n" in text
    assert "- app/legacy.py:1 slow: statements 40/25, nesting 0/3, branches 0/10, params 0/5\n" in text
    (tmp_path / ".phased-delivery").mkdir()
    (tmp_path / ".phased-delivery" / "helpers.json").write_text(json.dumps({"limits": {"lines": 9}}))
    code, rows, summary = run(tmp_path, files)
    bad = [x for x in rows if x["kind"] == "settings"]
    assert code == 1 and summary["errors"] == 1 and len(bad) == 1, rows
    assert bad[0]["file"] == ".phased-delivery/helpers.json" and "limits.lines" in bad[0]["msg"], rows


def test_pack_function_context_over_cap(tmp_path):
    code, rows, _ = run(tmp_path)
    assert code == 0, rows
    body = "".join(f"    x{i} = {i}\n" for i in range(10))
    (tmp_path / "app" / "views.py").write_text(f"def login():\n{body}    return render()\n")
    _, base = commit_base(tmp_path)
    changed_body = body.replace("x8 = 8", "x8 = 80")
    (tmp_path / "app" / "views.py").write_text(f"def login():\n{changed_body}    return render()\n")
    plan, repo = str(tmp_path / "plan"), str(tmp_path)
    plain = pack(plan, ["01.2"], repo, base)
    whole = pack(plan, ["01.2"], repo, base, function_context=True)
    assert "+    x8 = 80\n" in plain and "\n def login():\n" not in plain
    assert "\n def login():\n     x0 = 0\n" in whole and "+    x8 = 80\n" in whole
    tiny = pack(plan, ["01.2"], repo, base, cap=50, function_context=True)
    assert f"over the cap; run: git diff --function-context {base} -- " in tiny and "diff --git" not in tiny


def test_split_stage_order(tmp_path):
    def change(f):
        work_phase(f)
        brief(f, "01.1")["kind"] = "skeleton+interfaces"
        brief(f, "01.2").update(kind="integration", order="after 01.3")
        f[P1 + "01.3.json"] = stage("fill the limiter", "after 01.1", "30-150",
                                    [{"path": "app/ratelimit.py", "action": "edit", "role": "check_rate counts"}],
                                    [], ["check_rate"])
        brief(f, "01.3")["kind"] = "internals"
    code, rows, _ = run(tmp_path, changed(change))
    assert code == 0, rows


def work(title, path, uses=(), provides=(), action="create"):
    # estimated over 150 lines, so a phase of one such stage stands for a real phase (small-phase rule)
    s = stage(title, "first", "over 150", [{"path": path, "action": action, "role": "r"}], list(provides), list(uses))
    s["brief"]["kind"] = "internals"
    return s


def docs(sid):
    return stage("docs", "first", "under 30", [{"path": f"docs/{sid}.md", "action": "create", "role": "r"}], [], [])


def phased(depends, stages):
    # phase 01 is the example's, later phases are NN-p; the last phase is docs; depends: phase -> depends_on
    def change(f):
        last = max(depends)
        f["plan.json"]["phases"] = [{"phase": n, "dir": P1[:-1] if n == "01" else f"{n}-p", "name": n,
                                     "kind": "docs" if n == last else "work", "depends_on": d}
                                    for n, d in sorted(depends.items())]
        # 01.1 opens the work phase 01, so its internals stage passes the layers rule
        brief(f, "01.1")["kind"], brief(f, "01.2")["kind"] = "skeleton+interfaces", "internals"
        # and stands for a real phase beside the others (small-phase rule)
        brief(f, "01.2")["files"] = [{**x, "lines": "over 150"} for x in brief(f, "01.2")["files"]]
        for sid, s in stages.items():
            f[f"{sid[:2]}-p/phase.json"] = PHASE
            f[f"{sid[:2]}-p/{sid}.json"] = s
    return changed(change)


def test_phase_dependencies_declared(tmp_path):
    def plan(depends, uses):
        return phased({"01": [], "02": depends, "03": ["01", "02"]},
                      {"02.1": work("two", "app/two.py", uses), "03.1": docs("03.1")})
    code, rows, _ = run(tmp_path, plan(["01"], ["check_rate"]))
    assert code == 0, rows
    for depends, uses in (([], ["check_rate"]), (["01"], ["login"])):
        code, rows, _ = run(tmp_path, plan(depends, uses))
        assert code == 1 and kinds(rows), (depends, uses, rows)


def test_independent_phases_listed(tmp_path):
    def pairs(depends, stages):
        files = phased({"01": [], **depends, "04": ["01", "02", "03"]}, {**stages, "04.1": docs("04.1")})
        code, rows, _ = run(tmp_path, files)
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


def test_stage_over_budget(tmp_path):
    # edits weigh 5 + 2 + 2 + 0.5, the create 2.5: 12, the budget; one more small create (0.25) tips it over
    files = [{"path": "app/views.py", "action": "edit", "role": "r", "lines": "over 150"},
             {"path": "app/forms.py", "action": "edit", "role": "r", "lines": "30-150"},
             {"path": "app/models.py", "action": "edit", "role": "r", "lines": "30-150"},
             {"path": "app/urls.py", "action": "edit", "role": "r", "lines": "under 30"},
             {"path": "app/ratelimit.py", "action": "create", "role": "r", "lines": "over 150"}]
    (tmp_path / "app").mkdir()
    for name in ("forms.py", "models.py", "urls.py"):
        (tmp_path / "app" / name).write_text("")

    def sizes(extra, *flags):
        f = changed(lambda f: brief(f, "01.2").update(files=files + extra))
        _, rows, summary = run(tmp_path, f, *flags)
        return [x for x in rows if x["kind"] == "size"], summary

    at, _ = sizes([])
    assert at == []
    over, summary = sizes([{"path": "tests/test_limit.py", "action": "create", "role": "r", "lines": "under 30"}])
    assert [(x["level"], x["where"]) for x in over] == [("error", "01.2")]
    assert "12.25" in over[0]["msg"] and "budget 12" in over[0]["msg"] and "split" in over[0]["msg"]
    assert P1 + "phase.md" not in summary["rendered"]
    outline, _ = sizes([{"path": "tests/test_limit.py", "action": "create", "role": "r", "lines": "under 30"}],
                       "--outline")
    assert len(outline) == 1
