import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
from unittest import mock

import pytest
from conftest import refused_for_usage
from test_layered_plan import LOAD, OUTLINE_KEYS, layered, outlined
from test_pd_plan_check import P1, SPEC, changed, write
from test_run_throughs import BUILD, call_labels, fake_env, git

from pd.cli import run_phase, run_plan, select_models
from pd.rules.plan_driver import PlanState, next_plan_action
from pd.rules.plan_entries import entry_hashes
from pd.services.models import Routing

PLUGIN = Path(__file__).resolve().parents[2]
TABLE = PLUGIN / "models.json"
AVAILABLE = {"tool": "claude-code", "subagent_model_choice": "allowed",
             "models": [{"id": m, "efforts": ["low", "medium", "high"]} for m in ("haiku", "sonnet", "opus")]}
PLANNED = changed(layered)
REVIEW = {"structured": {"findings": []}}
KEPT = f"O1 (user, 2026-12-25). {SPEC}"
SPEC_FILE = f"## The user's words\n\n{SPEC}\n\n## Outcomes\n\n- {KEPT}\n\n## Decisions\n"
SPEC_REVIEWED = {"runs": [], "halt": None, "halts": [], "planned_picks": {}, "spec_review": [
    {"id": "O1", "item": KEPT, "verdict": "keep", "source": "user_words", "quote": SPEC, "smaller": "", "reason": "r",
     "at": "2026-12-25T00:00:00Z"}]}


def outline(phase_dir):
    stages = []
    for name in sorted(n for n in PLANNED if n.startswith(phase_dir) and not n.endswith("phase.json")):
        b = {**PLANNED[name]["brief"], "load": LOAD, "answers": []}
        b["tests"] = [t for t in b["tests"] if t["kind"] == "outcome"]
        stages.append({"id": name[len(phase_dir):-5], "brief": {k: b[k] for k in OUTLINE_KEYS}})
    return {"structured": {"phase": PLANNED[phase_dir + "phase.json"]["brief"], "stages": stages}}


LEVEL1 = {"structured": {"plan": PLANNED["plan.json"], "reader_answers": []}}
QUICK = [LEVEL1, outline(P1)]


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    r = tmp_path_factory.mktemp("base") / "repo"
    (r / "app").mkdir(parents=True)
    (r / "plan").mkdir()
    (r / "app" / "views.py").write_text("def login():\n    return render()\n")
    (r / "spec.md").write_text(SPEC_FILE)
    (r / "plan" / "planning.json").write_text(json.dumps(SPEC_REVIEWED))
    (r / "plan" / "models-available.json").write_text(json.dumps(AVAILABLE))
    (r / "plan" / "build.json").write_text(json.dumps(BUILD))
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        assert select_models.main([str(r / "plan" / "models-available.json"), "--table", str(TABLE),
                                   "--out", str(r / "plan" / "models.md")]) == 0
    git(r, "init", "-q")
    # no background auto-maintenance: repo's copytree races its maintenance.lock and fails on the vanished file
    git(r, "config", "maintenance.auto", "false")
    git(r, "config", "gc.auto", "0")
    git(r, "add", ".")
    git(r, "commit", "-q", "-m", "base")
    return r


@pytest.fixture
def repo(base, tmp_path):
    return Path(shutil.copytree(base, tmp_path / "repo", symlinks=True))


def plan(repo, steps, *extra):
    env = {**fake_env(repo, steps), "PYTHONPATH": str(PLUGIN)}
    args = [str(x) for x in (repo / "plan", "--spec", repo / "spec.md", "--repo", repo, "--table", TABLE,
                             "--work", repo.parent / "work",
                             *extra)]
    out, err = io.StringIO(), io.StringIO()
    with (mock.patch.dict(os.environ, env), contextlib.chdir(repo), contextlib.redirect_stdout(out),
          contextlib.redirect_stderr(err)):
        try:
            code = run_plan.main(args)
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
    return subprocess.CompletedProcess(args, code, out.getvalue(), err.getvalue())


def prompts(repo):
    path = repo.parent / "steps.json.calls"
    return [json.loads(line)[-1] for line in path.read_text().splitlines()] if path.exists() else []


def planning(repo):
    return json.loads((repo / "plan" / "planning.json").read_text())


HELPER = {"kind": "function", "name": "unused_helper", "shape": "unused_helper() -> None", "used_by": []}


def helper_draft():
    draft = outline(P1)
    stages = draft["structured"]["stages"]
    first = stages[0]["brief"]
    stages[0] = {**stages[0], "brief": {**first, "provides": [*first["provides"], HELPER]}}
    return draft


def test_plan_listed_internal_contract_dropped(repo):
    planned = PLANNED["plan.json"]
    phases = [{**planned["phases"][0], "provides": [*planned["phases"][0]["provides"], HELPER]},
              *planned["phases"][1:]]
    docs_only = {"id": "D2", "text": "Docs stay short.", "reason": "r", "phases": ["02"]}
    drafted = {**planned, "phases": phases, "decisions": [*planned["decisions"], docs_only]}
    last = outline(P1)
    last["structured"]["phase"] = {**last["structured"]["phase"], "how": "In memory, as D2 allows."}
    steps = [{"structured": {"plan": drafted, "reader_answers": []}}, helper_draft(), last]
    result = plan(repo, steps, "--size", "quick")
    assert result.returncode == 0, result.stderr
    assert "unused_helper" not in (repo / "plan" / "plan.json").read_text()
    phase = json.loads((repo / "plan" / P1 / "phase.json").read_text())
    assert phase["brief"]["how"] == 'In memory, as the decision "Docs stay short." allows.'
    record = planning(repo)
    assert [{k: d[k] for k in ("phase", "name")} for d in record["dropped"]] == [{"phase": "01", "name": "unused_helper"}]
    assert record["dropped"][0]["at"] and record["halt"] is None
    # the outline retry ran after the drop, so its run saw phase 01's entry as the driver left it: a rerun calls nothing
    assert plan(repo, [], "--size", "quick").returncode == 0 and prompts(repo) == []


def test_plan_json_size_follows_the_size_option(repo):
    work_only_draft = {**PLANNED["plan.json"], "phases": PLANNED["plan.json"]["phases"][:1]}
    steps = [{"structured": {"plan": work_only_draft, "reader_answers": []}}, outline(P1)]
    assert plan(repo, steps, "--size", "quick").returncode == 0
    written = json.loads((repo / "plan" / "plan.json").read_text())
    assert written["phases"][1:] == [{"phase": "02", "dir": "02-docs", "name": "Docs", "kind": "docs",
                                      "depends_on": ["01"]}]
    docs = repo / "plan" / "02-docs"
    assert sorted(p.name for p in docs.iterdir()) == ["phase.json", "phase.md"]
    size = written["size"]
    assert size == {"verdict": "quick", "evidence": ["a shared contract changes", "planned with --size quick"]}
    shutil.rmtree(docs)  # an older plan's docs phase that was never outlined has no folder
    result = plan(repo, [REVIEW] * 2)  # the rerun after a rescore: the reviews the quick run skipped
    assert result.returncode == 0, result.stderr
    assert (docs / "phase.json").exists()
    assert json.loads((repo / "plan" / "plan.json").read_text())["size"]["verdict"] == "full"


def test_rerun_outlines_a_phase_again_when_its_plan_entries_changed_since(repo):
    assert plan(repo, QUICK, "--size", "quick").returncode == 0
    path = repo / "plan" / "plan.json"
    held = json.loads(path.read_text())
    decided = [{**d, "reason": "one process only"} for d in held["decisions"]]  # D1 is in every phase's slice
    path.write_text(json.dumps({**held, "decisions": decided}))
    result = plan(repo, [REVIEW, outline(P1), REVIEW])
    assert result.returncode == 0, result.stderr
    layers = [(r["layer"], r["phase"]) for r in planning(repo)["runs"]][2:]
    assert layers == [("architecture", None), ("outline", "01"), ("outline-review", "01")]


def test_stale_outline_is_one_whose_own_plan_entries_differ_from_what_its_run_saw():
    built = PLANNED["plan.json"]
    now = entry_hashes(built, {}, {"spec": "the spec"})

    def after(seen, hashes=now):
        outlined = {"layer": "outline", "phase": "01", "result": "accepted", "findings": None,
                    **({} if seen is None else {"seen": {**now, **seen}})}
        runs = [ran("plan", "accepted"), ran("architecture", "accepted", findings=[]), outlined]
        state = PlanState(built, {"01": {}, "02": {}}, {"runs": runs}, None, "full", {}, 0.0, hashes)
        return next_plan_action(state).args["layer"]
    assert after({}) == "outline-review"
    assert after({"phase 01": "older"}) == after({"D1": "older"}) == after({"O1": "older"}) == "outline"
    assert after({"D9": "removed since"}) == "outline"
    # another phase's entry, a document and the outline's own stages are not the phase's plan entries
    assert after({"phase 02": "older", "spec": "older", "outline 01": "older", "01.1": "older"}) == "outline-review"
    assert after(None) == "outline-review"  # a run stamped before 0.63.0 saw nothing to compare
    assert after({"phase 01": "older"}, None) == "outline-review"


def test_finding_naming_an_unlisted_file_goes_to_a_plan_revise(repo):
    (repo / "tests").mkdir()
    (repo / "tests" / "test_views.py").write_text("from app.views import login\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "reader")
    # a slip the driver corrects: only an affected answer names a file
    answer = {"id": "r1", "verdict": "not_affected", "reason": "r", "command": "", "file": "tests/test_views.py"}
    finding = {"type": "load-fact-wrong", "when": "build", "phase": "01", "stage": None, "files": ["spec.md"],
               "evidence": "spec.md quotes the old label.", "recommendation": "List spec.md in phase 01."}
    revised = json.loads(json.dumps(PLANNED["plan.json"]))
    revised["phases"][0]["files"].append({"path": "spec.md", "action": "edit", "lines": "under 30"})
    # only the first plan is asked about the reader: its answer stands through the revises
    steps = [{"structured": {"plan": PLANNED["plan.json"]}}, {"structured": {"reader_answers": [answer]}}, REVIEW,
             outline(P1), {"structured": {"findings": [finding]}},
             {"structured": {"plan": {**PLANNED["plan.json"]}}},  # forgets the file: gated
             {"structured": {"plan": revised}}, outline_with_spec(), REVIEW]
    result = plan(repo, steps)
    assert result.returncode == 0, result.stderr
    runs = planning(repo)["runs"]
    assert [(x["layer"], x["result"]) for x in runs] == [
        ("plan", "drafted"), ("plan", "accepted"), ("architecture", "accepted"), ("outline", "accepted"),
        ("outline-review", "accepted"), ("plan", "failed"), ("plan", "accepted"), ("outline", "accepted"),
        ("outline-review", "accepted")]
    assert runs[4]["findings"][0]["when"] == "plan"
    calls = prompts(repo)
    assert "spec.md quotes the old label." in calls[5] and "spec.md quotes the old label." in calls[7]
    assert json.loads((repo / "plan" / "plan.json").read_text())["reader_answers"] == [{**answer, "file": ""}]
    notes = json.loads((repo / "plan" / P1 / "phase.json").read_text())["brief"].get("notes", [])
    assert not any("spec.md" in n for n in notes), notes


def outline_with_spec():
    draft = outline(P1)
    stage = draft["structured"]["stages"][0]["brief"]
    stage["files"] = [*stage["files"], {"path": "spec.md", "action": "edit", "role": "update", "lines": "under 30"}]
    return draft


def request(action):
    return {"structured": {"files_request": [{"path": "spec.md", "action": action, "lines": "under 30",
                                              "why": "spec.md quotes the old label."}]}}


def test_files_request_is_listed_by_the_driver_without_a_plan_call(repo):
    steps = [LEVEL1, REVIEW, request("edit"), outline_with_spec(), REVIEW]
    result = plan(repo, steps)
    assert result.returncode == 0, result.stderr
    runs = planning(repo)["runs"]
    assert [(x["layer"], x["result"]) for x in runs] == [
        ("plan", "accepted"), ("architecture", "accepted"), ("outline", "files"), ("outline", "accepted"),
        ("outline-review", "accepted")]
    listed = json.loads((repo / "plan" / "plan.json").read_text())["phases"][0]["files"]
    assert {"path": "spec.md", "action": "edit", "lines": "under 30"} in listed
    assert "spec.md quotes the old label." in prompts(repo)[3]
    # a request is no failed try: the outline is called again on the pair it had
    assert [runs[3][k] for k in ("model", "effort")] == [runs[2][k] for k in ("model", "effort")]


def test_files_request_the_driver_could_not_list_goes_to_a_plan_revise():
    finding = {"type": "files-request", "when": "plan", "phase": "01", "stage": None, "files": ["spec.md"]}

    def after(listed, tried):
        last = {"kind": "outline", "layer": "outline", "phase": "01", "result": "files", "findings": [finding],
                "listed": listed, "up": 0, "run": {"tries": {"outline 01 files": tried}}}
        act = next_plan_action(PlanState(PLANNED["plan.json"], {}, {"runs": []}, last, "full", {}, 0.0))
        return act.kind, act.args.get("layer"), act.args.get("up"), act.args.get("reason")
    assert after(True, 0) == ("outline", "outline", 0, None)
    assert after(False, 0) == ("revise", "plan", 0, None)
    assert after(True, 2) == ("halt", "outline", None, "outline-failed")  # the third request of one run


def ran(layer, result, phase=None, findings=None, **more):
    return {"layer": layer, "phase": phase, "result": result, "findings": findings, **more}


PAIR = {"model": "m", "effort": "high", "name": "m high", "tool": "codex"}


def finding(when, text):
    return {"type": "contract-conflict", "when": when, "phase": "01", "stage": None, "files": ["spec.md"],
            "evidence": text, "recommendation": "r"}


def step(runs, last=None):
    act = next_plan_action(PlanState(PLANNED["plan.json"], {}, {"runs": runs}, last, "full", {}, 0.0))
    return act.kind, act.args.get("layer"), act.args.get("phase"), [f["evidence"] for f in act.args.get("findings", [])]


REVIEWED = [ran("plan", "accepted"), ran("architecture", "accepted", findings=[]), ran("outline", "accepted", "01")]


@pytest.mark.parametrize("failed", ["failed", "error"])
def test_plan_finding_is_revised_again_after_its_revise_halted(failed):
    asked = ran("outline-review", "accepted", "01", [finding("plan", "needs spec.md")])
    assert step([*REVIEWED, asked, ran("plan", failed)]) == ("revise", "plan", None, ["needs spec.md"])


def test_revise_answering_with_a_files_request_keeps_the_reviews_findings():
    asked = finding("plan", "the request")
    runs = [*REVIEWED, ran("outline-review", "accepted", "01", [finding("now", "the review")]),
            ran("outline", "files", "01", [asked], listed=True)]
    last = {"kind": "revise", "layer": "outline", "phase": "01", "review": True, "result": "files",
            "findings": [asked], "listed": True, "up": 1, "run": {"tries": {}}}
    act = next_plan_action(PlanState(PLANNED["plan.json"], {}, {"runs": runs}, last, "full", {}, 0.0))
    assert (act.kind, act.args["review"], act.args["up"]) == ("revise", True, 1)
    assert [f["evidence"] for f in act.args["findings"]] == ["the review", "the request"]


def test_revise_after_a_review_that_ends_in_error_is_tried_again():
    """Its failures count under the revise key (a fresh revise's under the fresh key, a draft's leave them whole), the
    third is followed by one step-up try and a failed step-up try halts naming both picks. A first revise resumes the
    layer's session, a fresh revise's first try and a step-up try start one, and a check that ends in error is tried
    again as a check under its review layer's draft key."""
    session = {"layer": "outline", "phase": "01", "result": "accepted", "session": "s", "folder": "f", "pick": "m low",
               "ended": "2026-12-21T00:00:00Z"}

    def after(tried, key="revise", runs=(), **more):
        last = {"kind": "revise", "layer": "outline", "phase": "01", "review": True, "result": "error",
                "findings": [finding("now", "the review")], "outside": [], "up": 0, "pair": PAIR,
                "run": {"tries": {"outline 01 draft": 2, f"outline 01 {key}": tried},
                        "failed": {f"outline 01 {key}": [["p1"], ["p2"]][:tried]}}, **more}
        return next_plan_action(PlanState(PLANNED["plan.json"], {}, {"runs": list(runs)}, last, "full", {}, 0.0))
    first, third = after(0, runs=[session]), after(2)
    assert (first.kind, first.args["up"], first.args["run"]["tries"]["outline 01 revise"]) == ("revise", 0, 1)
    assert "step_up" not in first.args and first.args["retry"]
    assert first.args["resume"] == {"after": "f", "pick": "m low", "tool": "claude-code"}
    assert (third.kind, third.args["up"], third.args["step_up"]["from"]) == ("revise", 1, "m high")
    assert third.args["step_up"]["tool"] == "codex"
    assert len(third.args["step_up"]["failed"]) == 3 and "resume" not in third.args and "retry" not in third.args
    halt = after(0, step_up={"from": "m high", "failed": []}, up=1)
    assert (halt.kind, halt.args["reason"]) == ("halt", "outline-failed")
    assert "from m high to m high" in halt.args["detail"]
    later = after(0, run={"tries": {}, "stepped": {"outline 01 revise": "a low"}}, up=1)  # after a files request
    assert (later.kind, "from a low to m high" in later.args["detail"]) == ("halt", True)
    given = {"fresh": True, "now": [finding("now", "the review")], "verdicts": [{"id": "OR01-1"}]}
    fresh = after(0, "fresh", runs=[session], **given)
    assert fresh.args["run"]["tries"] == {"outline 01 draft": 2, "outline 01 fresh": 1}
    assert {k: fresh.args[k] for k in given} == given and fresh.args["resume"]["after"] == "f"
    assert after(2, "fresh", **given).args["step_up"]["from"] == "m high"
    old = [*REVIEWED[:2], session, ran("outline-review", "accepted", "01", [finding("now", "stored before ids")])]
    legacy = next_plan_action(PlanState(PLANNED["plan.json"], {}, {"runs": old}, None, "full", {}, 0.0))
    assert (legacy.kind, "now" in legacy.args, "resume" in legacy.args) == ("revise", False, False)
    checked = {"kind": "check", "layer": "outline-review", "phase": "01", "step": "check", "result": "error", "up": 0,
               "answered": [], "answers": [], "pair": PAIR, "outside": [], "run": {"tries": {}}}
    again = next_plan_action(PlanState(PLANNED["plan.json"], {}, {"runs": []}, checked, "full", {}, 0.0))
    assert (again.kind, again.args["layer"], again.args["step"]) == ("check", "outline-review", "check")
    assert again.args["run"]["tries"] == {"outline-review 01 draft": 1} and again.args["retry"]


def test_brief_retry_answering_its_items_alone_keeps_the_failed_brief(repo):
    """Its first try asks for a file at the items step: the driver lists it, and the next try drafts again."""
    check = PLANNED[P1 + "01.1.json"]["brief"]["checks"][0]
    write(repo, changed(layered, outlined))
    # driver_briefs off: 01.2 is small, and the steps run out at its brief call
    (repo / "plan" / "build.json").write_text(json.dumps(
        {**BUILD, "check_rules": [{"files": "app/*.py", "tests": "tests/test_limit.py"}], "driver_briefs": False}))
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "plan")
    draft = {k: v for k, v in PLANNED[P1 + "01.1.json"]["brief"].items() if k not in ("files", "item_answers")}

    def answer(command):
        return {"structured": {"item_answers": [{"id": "t1", "verdict": "in_checks", "reason": "r", "file": "",
                                                 "command": command}]}}
    drafted = {"structured": {"brief": {**draft, "load": LOAD}}}
    steps = [drafted, request("edit"), drafted, answer(""), answer(check)]
    args = [str(x) for x in (repo / "plan" / P1, "--repo", repo, "--table", TABLE, "--work", repo.parent / "work")]
    with (mock.patch.dict(os.environ, {**fake_env(repo, steps), "PYTHONPATH": str(PLUGIN)}), contextlib.chdir(repo),
          contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
        run_phase.main(args)  # halts at 01.2's brief, the steps used up
    assert [r["result"] for r in planning(repo)["runs"][:5]] == ["drafted", "files", "drafted", "failed", "accepted"]
    assert "spec.md" in [f["path"] for f in json.loads((repo / "plan/plan.json").read_text())["phases"][0]["files"]]
    stage = json.loads((repo / "plan" / P1 / "01.1.json").read_text())
    assert "spec.md" in [f["path"] for f in stage["brief"]["files"]]
    assert stage["brief"]["goal"] == draft["goal"] and stage["brief"]["item_answers"][0]["command"] == check


def brief_run(repo, build):
    """The fake claude holds 01.1's brief answers only: the steps run out at 01.2's brief call, when it makes one."""
    write(repo, changed(layered, outlined))
    (repo / "plan" / "build.json").write_text(json.dumps({**BUILD, **build}))
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "plan")
    check = PLANNED[P1 + "01.1.json"]["brief"]["checks"][0]
    draft = {k: v for k, v in PLANNED[P1 + "01.1.json"]["brief"].items() if k not in ("files", "item_answers")}
    answer = {"structured": {"item_answers": [{"id": "t1", "verdict": "in_checks", "reason": "r", "file": "",
                                               "command": check}]}}
    steps = [{"structured": {"brief": {**draft, "load": LOAD}}}, answer]
    args = [str(x) for x in (repo / "plan" / P1, "--repo", repo, "--table", TABLE, "--work", repo.parent / "work")]
    with (mock.patch.dict(os.environ, {**fake_env(repo, steps), "PYTHONPATH": str(PLUGIN)}), contextlib.chdir(repo),
          contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
        run_phase.main(args)


RULES = [{"files": "app/*.py", "tests": "tests/test_limit.py"}]


@pytest.mark.parametrize("build, driver", [
    ({"test_command": "pytest", "check_rules": RULES}, True),
    ({"test_command": "pytest", "check_rules": RULES, "driver_briefs": False}, False),
    ({"check_rules": RULES}, False),
])
def test_small_stage_brief_written_by_the_driver_or_the_brief_call(repo, build, driver):
    """Without a test_command the driver cannot write the checks of a stage a check rule matches."""
    brief_run(repo, build)
    labels = call_labels(repo.parent / "work")
    record = json.loads((repo / "plan" / P1 / "01.2.json").read_text()).get("record", {})
    assert ("brief-01.2" in labels) == (not driver)
    assert record.get("brief_by") == ("driver" if driver else None)


@pytest.mark.parametrize("count, thinking", [(8, 3), (3, 1), (1, 0)])
def test_outline_of_1500_lines_takes_a_high_effort_row(repo, count, thinking):
    """A thinking need of 3 stands for 1500 planned lines or more, 1 for 500 to 1499 and 0 for fewer; an "over 150"
    file counts as 200."""
    planned = json.loads(json.dumps(PLANNED["plan.json"]))
    first = planned["phases"][0]
    files = [{"path": f"app/n{i}.py", "action": "edit", "lines": "over 150"} for i in range(count)]
    planned["phases"][0] = {**first, "files": files, "provides": first["provides"][:1]}
    routed = []
    original = Routing.route

    def record(self, role, needs, steps, tool):
        routed.append((role, needs))
        return original(self, role, needs, steps, tool)
    with mock.patch.object(Routing, "route", record):
        plan(repo, [{"structured": {"plan": planned, "reader_answers": []}}, outline(P1)], "--size", "quick")
    assert next(n["thinking"] for r, n in routed if r == "outline") == thinking
    run = next(x for x in planning(repo)["runs"] if x["layer"] == "outline")
    if thinking == 3:
        assert (run["model"], run["effort"]) == ("sonnet", "high"), run


def test_brief_call_prompt_carries_the_plan_slice_and_the_phase_stages(repo):
    write(repo, changed(layered, outlined))
    stages = {p.stem: json.loads(p.read_text())["brief"] for p in sorted((repo / "plan" / P1).glob("01.*.json"))}
    brief_run(repo, {"driver_briefs": False})
    prompt = prompts(repo)[0]
    plan = json.loads((repo / "plan" / "plan.json").read_text())
    slice_ = json.loads(next(x for x in prompt.splitlines() if x.startswith("- Plan slice: "))[len("- Plan slice: "):])
    assert [d["id"] for d in slice_["decisions"]] == [d["id"] for d in plan["decisions"]
                                                      if {"01", "all"} & set(d["phases"])]
    assert [o["id"] for o in slice_["outcomes"]] == [o["id"] for o in plan["outcomes"] if o["phase"] == "01"]
    assert [p["phase"] for p in slice_["other_phases"]] == [p["phase"] for p in plan["phases"] if p["phase"] != "01"]
    others = [json.loads(x.strip()[2:]) for x in prompt.split("- Other stages:\n")[1].splitlines()
              if x.startswith("  - ")]
    assert [o["id"] for o in others] == [i for i in stages if i != "01.1"]


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
@pytest.mark.parametrize("ends, earlier", [
    ([refused_for_usage()], []), ([{"exit": 7}, {"exit": 7}], [("claude-code", "stalled", "draft")]),
], ids=["out-of-quota", "stalled-twice"])
def test_an_outline_call_its_tool_cannot_finish_is_drafted_again_on_codex(repo, claude_first, ends, earlier):
    table = claude_first(repo, repo / "plan", TABLE)
    steps = [LEVEL1, *ends, outline(P1)]
    plan(repo, steps, "--size", "quick", "--table", str(table))
    runs = [r for r in planning(repo)["runs"] if (r["layer"], r["phase"]) == ("outline", "01")]
    assert [(r["tool"], r["result"], r["step"]) for r in runs] == [
        *earlier, ("claude-code", "moved", "draft"), ("codex", "accepted", "draft")]


def test_unmarked_item_and_missing_users_words_halt_before_any_model_call(repo):
    (repo / "spec.md").write_text(f"## Outcomes\n\n- {KEPT}\n\n## Decisions\n\n- D2. Count logins in memory.\n")
    result = plan(repo, [])
    halt, runs = planning(repo)["halt"], planning(repo)["runs"]
    assert (result.returncode, halt["reason"], runs, prompts(repo)) == (10, "spec-format", [], [])
    faults = halt["detail"].splitlines()
    assert [faults[0].split("`")[1], *(f.split(":")[0] for f in faults[1:])] == ["The user's words", "D2"]


def verdict(item_id, name, quote=""):
    return {"id": item_id, "verdict": name, "source": "user_words" if quote else "none", "quote": quote,
            "smaller": "", "reason": f"reason for {item_id}"}


def listed(detail):
    sides, side = {}, None
    for line in detail.splitlines():
        if line.startswith("- "):
            sides[side].append(tuple(line.split()[1:3]))
        else:
            side = line.split()[-1].rstrip(":")
            sides[side] = []
    return sides


def test_spec_items_are_judged_until_kept_or_twice_refused_and_cut_items_are_reported(repo):
    (repo / "plan" / "planning.json").unlink()
    d2, d3, d4 = ("D2 (session, 2026-12-25). Count logins in memory.",
                  "D3 (session, 2026-12-25). Lock the account.", "D4 (session, 2026-12-25). Mail an alert.")
    spec = f"## The user's words\n\n{SPEC}\n\n## Outcomes\n\n- {KEPT}\n\n## Decisions\n\n- {d2}\n"
    (repo / "spec.md").write_text(f"{spec}- {d3}\n- {d4}\n")
    first = plan(repo, [{"structured": {"spec_verdicts": [
        verdict("O1", "keep", SPEC), verdict("D2", "cut"), verdict("D3", "ask"), verdict("D4", "cut")]}}])
    assert (first.returncode, planning(repo)["halt"]["reason"], len(prompts(repo))) == (10, "spec-verdicts", 1)
    assert listed(planning(repo)["halt"]["detail"]) == {"session": [("D2", "cut"), ("D4", "cut")],
                                                        "user": [("D3", "ask")]}
    (repo / "spec.md").write_text(f"{spec}- {d3} Only for an hour.\n")
    second = plan(repo, [{"structured": {"spec_verdicts": [verdict("D2", "cut"), verdict("D3", "keep", SPEC)]}}])
    assert second.returncode == 10, second.stderr
    sent = [json.loads(line[4:])["id"] for line in prompts(repo)[0].splitlines() if line.startswith('  - {"id"')]
    assert sent == ["D2", "D3"]
    assert listed(planning(repo)["halt"]["detail"]) == {"user": [("D2", "cut")]}
    third = plan(repo, QUICK, "--size", "quick")
    assert third.returncode == 0, third.stderr
    assert [x["layer"] for x in planning(repo)["runs"]] == ["spec-review", "spec-review", "plan", "outline"]
    trimmed = [line.split(": ", 1) for line in third.stdout.splitlines() if line.startswith("Spec item ")]
    assert [(head.split()[2:], rest.split("; reason: ")) for head, rest in trimmed] == [
        (["D4", "cut"], [d4, "reason for D4"])]


def test_third_plan_finding_of_a_phases_review_halts():
    def after(tried):
        last = {"kind": "outline-review", "layer": "outline-review", "phase": "01", "result": "accepted",
                "findings": [finding("plan", "drop budgets.save")],
                "run": {"tries": {"outline-review 01 replan": tried}}}
        act = next_plan_action(PlanState(PLANNED["plan.json"], {}, {"runs": []}, last, "full", {}, 0.0))
        return act.kind, act.args["layer"], act.args.get("reason"), "drop budgets.save" in act.args.get("detail", "")
    assert after(1) == ("revise", "plan", None, False)
    assert after(2) == ("halt", "outline-review", "outline-failed", True)


def test_quick_run_reviews_an_outline_that_keeps_a_candidate():
    stages = {"01.1": {"brief": {"answers": [{"candidate": "top-step", "answer": "keep"}]}}}
    plan = {"phases": PLANNED["plan.json"]["phases"][:1]}
    act = next_plan_action(PlanState(plan, {"01": stages}, {"runs": REVIEWED}, None, "quick", {}, 0.0))
    assert act.kind == "outline-review"
