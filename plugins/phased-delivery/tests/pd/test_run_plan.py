"""Run-throughs of pd.cli.run_plan with the fake claude over one repository fixture: the rate-limit plan of
test_pd_plan_check, answered by the planner calls as structured output."""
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
from test_run_throughs import (BUILD, TOOL_NAMES, assert_one_move, assert_runs_once, call_labels, continues, cut_off,
                               fake_env, first_on, git, launched, transcribed)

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


def outline(phase_dir):
    """The outline call's answer for the phase in phase_dir of PLANNED: its brief and outline stages."""
    stages = []
    for name in sorted(n for n in PLANNED if n.startswith(phase_dir) and not n.endswith("phase.json")):
        b = {**PLANNED[name]["brief"], "load": LOAD, "answers": []}
        b["tests"] = [t for t in b["tests"] if t["kind"] == "outcome"]
        stages.append({"id": name[len(phase_dir):-5], "brief": {k: b[k] for k in OUTLINE_KEYS}})
    return {"structured": {"phase": PLANNED[phase_dir + "phase.json"]["brief"], "stages": stages}}


LEVEL1 = {"structured": {"plan": PLANNED["plan.json"], "reader_answers": []}}
QUICK = [LEVEL1, outline(P1), outline("02-p/")]


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    """The repository the runs share: app/views.py, spec.md and a plan folder with its models.md and build.json."""
    r = tmp_path_factory.mktemp("base") / "repo"
    (r / "app").mkdir(parents=True)
    (r / "plan").mkdir()
    (r / "app" / "views.py").write_text("def login():\n    return render()\n")
    (r / "spec.md").write_text(SPEC)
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
    """pd.cli.run_plan on repo's plan folder with the fake claude taking steps, in this process."""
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
    """Each fake claude call's prompt, in order."""
    path = repo.parent / "steps.json.calls"
    return [json.loads(line)[-1] for line in path.read_text().splitlines()] if path.exists() else []


def planning(repo):
    return json.loads((repo / "plan" / "planning.json").read_text())


HELPER = {"kind": "function", "name": "unused_helper", "shape": "unused_helper() -> None", "used_by": []}


def helper_draft():
    """Phase 01's outline draft whose first stage also provides HELPER, which nothing uses."""
    draft = outline(P1)
    stages = draft["structured"]["stages"]
    first = stages[0]["brief"]
    stages[0] = {**stages[0], "brief": {**first, "provides": [*first["provides"], HELPER]}}
    return draft


def test_plan_listed_internal_contract_dropped(repo):
    """A contract plan.json gives phase 01 that no stage uses is deleted from plan.json by the driver at the final
    check and recorded under planning.json's dropped; the outline retry step left for phase 01 is not needed."""
    planned = PLANNED["plan.json"]
    phases = [{**planned["phases"][0], "provides": [*planned["phases"][0]["provides"], HELPER]},
              *planned["phases"][1:]]
    steps = [{"structured": {"plan": {**planned, "phases": phases}, "reader_answers": []}}, helper_draft(),
             outline("02-p/"), outline(P1)]
    result = plan(repo, steps, "--size", "quick")
    assert result.returncode == 0, result.stderr
    assert "unused_helper" not in (repo / "plan" / "plan.json").read_text()
    record = planning(repo)
    assert [{k: d[k] for k in ("phase", "name")} for d in record["dropped"]] == [{"phase": "01", "name": "unused_helper"}]
    assert record["dropped"][0]["at"] and record["halt"] is None
    # the outline retry ran after the drop, so its run saw phase 01's entry as the driver left it: a rerun calls nothing
    assert plan(repo, [], "--size", "quick").returncode == 0 and prompts(repo) == []


def test_plan_json_size_follows_the_size_option(repo):
    assert plan(repo, QUICK, "--size", "quick").returncode == 0
    size = json.loads((repo / "plan" / "plan.json").read_text())["size"]
    assert size == {"verdict": "quick", "evidence": ["a shared contract changes", "planned with --size quick"]}
    result = plan(repo, [REVIEW] * 3)  # the rerun after a rescore: the reviews the quick run skipped
    assert result.returncode == 0, result.stderr
    assert json.loads((repo / "plan" / "plan.json").read_text())["size"]["verdict"] == "full"


def test_rerun_outlines_a_phase_again_when_its_plan_entries_changed_since(repo):
    """A phase whose plan.json entries changed after its outline was accepted is outlined again before its review."""
    assert plan(repo, QUICK, "--size", "quick").returncode == 0
    path = repo / "plan" / "plan.json"
    held = json.loads(path.read_text())
    decided = [{**d, "reason": "one process only"} for d in held["decisions"]]  # D1 is in every phase's slice
    path.write_text(json.dumps({**held, "decisions": decided}))
    result = plan(repo, [REVIEW, outline(P1), REVIEW, outline("02-p/"), REVIEW])
    assert result.returncode == 0, result.stderr
    layers = [(r["layer"], r["phase"]) for r in planning(repo)["runs"]][3:]
    assert layers == [("architecture", None), ("outline", "01"), ("outline-review", "01"), ("outline", "02"),
                      ("outline-review", "02")]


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
    finding = {"type": "load-fact-wrong", "when": "build", "phase": "01", "stage": None, "files": ["spec.md"],
               "evidence": "spec.md quotes the old label.", "recommendation": "List spec.md in phase 01."}
    revised = json.loads(json.dumps(PLANNED["plan.json"]))
    revised["phases"][0]["files"].append({"path": "spec.md", "action": "edit", "lines": "under 30"})
    steps = [LEVEL1, REVIEW, outline(P1), {"structured": {"findings": [finding]}},
             {"structured": {"plan": {**PLANNED["plan.json"]}, "reader_answers": []}},  # forgets the file: gated
             {"structured": {"plan": revised, "reader_answers": []}}, outline(P1), REVIEW, outline("02-p/"), REVIEW]
    result = plan(repo, steps)
    assert result.returncode == 0, result.stderr
    runs = planning(repo)["runs"]
    assert [(x["layer"], x["result"]) for x in runs] == [
        ("plan", "accepted"), ("architecture", "accepted"), ("outline", "accepted"), ("outline-review", "accepted"),
        ("plan", "failed"), ("plan", "accepted"), ("outline", "accepted"), ("outline-review", "accepted"),
        ("outline", "accepted"),
        ("outline-review", "accepted")]
    assert runs[3]["findings"][0]["when"] == "plan"
    calls = prompts(repo)
    assert "spec.md quotes the old label." in calls[4] and "spec.md quotes the old label." in calls[6]
    notes = json.loads((repo / "plan" / P1 / "phase.json").read_text())["brief"].get("notes", [])
    assert not any("spec.md" in n for n in notes), notes


def request(action):
    return {"structured": {"files_request": [{"path": "spec.md", "action": action, "lines": "under 30",
                                              "why": "spec.md quotes the old label."}]}}


def test_files_request_is_listed_by_the_driver_without_a_plan_call(repo):
    steps = [LEVEL1, REVIEW, request("edit"), outline(P1), REVIEW, outline("02-p/"), REVIEW]
    result = plan(repo, steps)
    assert result.returncode == 0, result.stderr
    runs = planning(repo)["runs"]
    assert [(x["layer"], x["result"]) for x in runs] == [
        ("plan", "accepted"), ("architecture", "accepted"), ("outline", "files"), ("outline", "accepted"),
        ("outline-review", "accepted"), ("outline", "accepted"), ("outline-review", "accepted")]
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
    """The next action's kind, layer, phase and its findings' evidence, from planning.json's runs and last."""
    act = next_plan_action(PlanState(PLANNED["plan.json"], {}, {"runs": runs}, last, "full", {}, 0.0))
    return act.kind, act.args.get("layer"), act.args.get("phase"), [f["evidence"] for f in act.args.get("findings", [])]


REVIEWED = [ran("plan", "accepted"), ran("architecture", "accepted", findings=[]), ran("outline", "accepted", "01")]


@pytest.mark.parametrize("failed", ["failed", "error"])
def test_plan_finding_is_revised_again_after_its_revise_halted(failed):
    """A rerun after plan-failed takes the plan finding to a plan revise again, not to a plan call without it."""
    asked = ran("outline-review", "accepted", "01", [finding("plan", "needs spec.md")])
    assert step([*REVIEWED, asked, ran("plan", failed)]) == ("revise", "plan", None, ["needs spec.md"])


def test_revise_answering_with_a_files_request_keeps_the_reviews_findings():
    """The call after a listed files request is still the revise after the review, with its now findings."""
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
    """A brief whose item answer fails the gate is retried once in the same session; the retry returns the corrected
    answer alone, and the driver gates the brief it kept: no second draft and no second items step."""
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
    steps = [{"structured": {"brief": {**draft, "load": LOAD}}}, answer(""), answer(check)]
    args = [str(x) for x in (repo / "plan" / P1, "--repo", repo, "--table", TABLE, "--work", repo.parent / "work")]
    with (mock.patch.dict(os.environ, {**fake_env(repo, steps), "PYTHONPATH": str(PLUGIN)}), contextlib.chdir(repo),
          contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
        run_phase.main(args)  # halts at 01.2's brief, the steps used up
    assert call_labels(repo.parent / "work")[:4] == ["brief-01.1", "brief-01.1-items", "brief-01.1-retry", "brief-01.2"]
    assert [r["result"] for r in planning(repo)["runs"][:3]] == ["drafted", "failed", "accepted"]
    stage = json.loads((repo / "plan" / P1 / "01.1.json").read_text())
    assert stage["brief"]["goal"] == draft["goal"] and stage["brief"]["item_answers"][0]["command"] == check


def brief_run(repo, build):
    """run_phase on phase 01 of the planned repository with build.json = BUILD plus build, the fake claude holding
    01.1's brief answers only. The steps run out at 01.2's brief call, when it makes one."""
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
    """A small outline stage's brief is written by the driver when driver_briefs is on and its checks can be
    written; otherwise the brief call writes it."""
    brief_run(repo, build)
    labels = call_labels(repo.parent / "work")
    record = json.loads((repo / "plan" / P1 / "01.2.json").read_text()).get("record", {})
    assert ("brief-01.2" in labels) == (not driver)
    assert record.get("brief_by") == ("driver" if driver else None)


@pytest.mark.parametrize("count, thinking", [(8, 3), (3, 1), (1, 0)])
def test_outline_of_1500_lines_takes_a_high_effort_row(repo, count, thinking):
    """The outline call of a phase entry planning 1500 lines or more is routed with a thinking need of 3, so it runs at
    high effort; 500 to 1499 lines keep 1 and fewer keep 0."""
    planned = json.loads(json.dumps(PLANNED["plan.json"]))
    first = planned["phases"][0]
    files = [{"path": f"app/n{i}.py", "action": "create", "lines": "over 150"} for i in range(count)]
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
    """A brief call's prompt holds the plan slice of its phase, its stage's outline, the phase brief and one bullet per
    other stage of the phase."""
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
    steps = [LEVEL1, *ends, outline(P1), outline("02-p/")]
    plan(repo, steps, "--size", "quick", "--table", str(table))
    runs = [r for r in planning(repo)["runs"] if (r["layer"], r["phase"]) == ("outline", "01")]
    assert [(r["tool"], r["result"], r["step"]) for r in runs] == [
        *earlier, ("claude-code", "moved", "draft"), ("codex", "accepted", "draft")]


NOW_FINDING = {**finding("now", "the label differs"), "files": []}
DISPUTED = [{"id": "AR1", "answer": "disputed", "entries": [], "line": "app/views.py:1"}]
FULL = [LEVEL1, {"structured": {"findings": [NOW_FINDING]}},
        {"structured": {**LEVEL1["structured"], "finding_answers": DISPUTED}},
        {"structured": {"findings": [], "verdicts": [{"id": "AR1", "verdict": "withdrawn", "reason": "r"}]}},
        outline(P1), REVIEW, outline("02-p/"), REVIEW]
# exchange: (the cut off call's label, its step among the calls, the input lines a new session of it holds)
EXCHANGES = {"draft": ("plan", 0, ("- Plan folder: ", "- Spec: ")),
             "revise": ("plan", 2, ("- Plan folder: ", "- Spec: ", "- Findings:")),
             "check": ("architecture-check", 3, ("- Plan folder: ", "- Findings:", "- Answers:")),
             "items": ("brief-01.1-items", 1, ("- Plan slice: ",))}


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_planning_exchange_moves_between_tools(base, tmp_path, monkeypatch, claude_first):
    for tool in TOOL_NAMES:
        for how in ("refused", "stalled"):
            for exchange in EXCHANGES:
                repo = Path(shutil.copytree(base, tmp_path / f"{tool}-{how}-{exchange}" / "repo", symlinks=True))
                with monkeypatch.context() as patched:
                    _exchange_moves(repo, patched, claude_first, (tool, how, exchange))


def _exchange_moves(repo, monkeypatch, offer, case):
    tool, how, exchange = case
    label, at, inputs = EXCHANGES[exchange]
    if exchange == "items":
        write(repo, changed(layered, outlined))
        (repo / "plan" / "build.json").write_text(json.dumps(
            {**BUILD, "check_rules": [{"files": "app/*.py", "tests": "tests/test_limit.py"}], "driver_briefs": False}))
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "plan")
    table = offer(repo, repo / "plan", TABLE)
    first_on(tool, monkeypatch, repo.parent)
    cut = cut_off(tool, how)
    if exchange == "items":
        output = _briefed(repo, table, cut)
    else:
        steps = [LEVEL1, outline(P1), outline("02-p/")] if exchange == "draft" else FULL
        size = ("--size", "quick") if exchange == "draft" else ()
        result = plan(repo, transcribed([*steps[:at], *cut, *steps[at:]]), "--table", str(table), *size)
        output = result.stdout + result.stderr
        assert result.returncode == 0, output
    assert_one_move(output, label, tool, how)
    calls, other = launched(repo.parent), TOOL_NAMES[1 - TOOL_NAMES.index(tool)]
    assert [x[0] for x in calls[at:at + len(cut) + 1]] == [*[tool] * len(cut), other], calls
    if exchange in ("revise", "check"):
        assert continues(calls[at][1]), calls[at][1]
    moved = calls[at + len(cut)]
    assert not continues(moved[1]), moved[1]
    assert all(any(line.startswith(x) for line in moved[2].splitlines()) for x in inputs), moved[2]
    if exchange == "items":
        assert call_labels(repo.parent / "work")[at + len(cut)] == "brief-01.1"  # it drafts again
    assert_runs_once(repo, calls, how)


def _briefed(repo, table, cut):
    """The output of a phase run whose brief items step is cut off, stopped by a question at the next brief."""
    brief = PLANNED[P1 + "01.1.json"]["brief"]
    check = brief["checks"][0]
    briefed = {"structured": {"brief": {**{k: v for k, v in brief.items() if k not in ("files", "item_answers")},
                                        "load": LOAD}}}
    answered_items = {"structured": {"item_answers": [{"id": "t1", "verdict": "in_checks", "reason": "r", "file": "",
                                                       "command": check}]}}
    question = {"question": "q", "options": ["a", "b"], "recommendation": "a", "why": "w"}
    steps = transcribed([briefed, *cut, briefed, answered_items, {"structured": {"questions": [question]}}])
    args = [str(x) for x in (repo / "plan" / P1, "--repo", repo, "--table", table, "--work", repo.parent / "work")]
    out = io.StringIO()
    with (mock.patch.dict(os.environ, {**fake_env(repo, steps), "PYTHONPATH": str(PLUGIN)}), contextlib.chdir(repo),
          contextlib.redirect_stdout(out), contextlib.redirect_stderr(out)):
        assert run_phase.main(args) == 10, out.getvalue()
    stage = json.loads((repo / "plan" / P1 / "01.1.json").read_text())
    assert stage["brief"]["item_answers"][0]["command"] == check, out.getvalue()
    return out.getvalue()
