"""Run-throughs of pd.cli.run_plan with the fake claude over one repository fixture: the rate-limit plan of
test_pd_plan_check, answered by the planner calls as structured output."""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from types import SimpleNamespace
from unittest import mock

import pytest
from test_layered_plan import LOAD, OUTLINE_KEYS, layered
from test_pd_plan_check import P1, SPEC, changed
from test_run_throughs import BUILD, fake_env, git

from pd.cli import plan_check, run_plan, select_models
from pd.data.files import validate
from pd.data.plan import schema
from pd.services import run_plan as run_plan_service

PLUGIN = Path(__file__).resolve().parents[2]
TABLE = PLUGIN / "models.json"
AVAILABLE = {"tool": "claude-code", "subagent_model_choice": "allowed",
             "models": [{"id": m, "efforts": ["low", "medium", "high"]} for m in ("haiku", "sonnet", "opus")]}
PLANNED = changed(layered)
REVIEW = {"structured": {"findings": []}}
QUESTION = {"question": "Where do counts live?", "options": ["memory", "redis"], "recommendation": "memory",
            "why": "one process"}


def outline(phase_dir):
    """The outline call's answer for the phase in phase_dir of PLANNED: its brief and outline stages."""
    stages = []
    for name in sorted(n for n in PLANNED if n.startswith(phase_dir) and not n.endswith("phase.json")):
        b = {**PLANNED[name]["brief"], "load": LOAD, "answers": []}
        b["tests"] = [t for t in b["tests"] if t["kind"] == "outcome"]
        stages.append({"id": name[len(phase_dir):-5], "brief": {k: b[k] for k in OUTLINE_KEYS}})
    return {"structured": {"phase": PLANNED[phase_dir + "phase.json"]["brief"], "stages": stages}}


LEVEL1 = {"structured": {"plan": PLANNED["plan.json"], "reader_answers": []}}
FULL = [LEVEL1, REVIEW, outline(P1), REVIEW, outline("02-p/"), REVIEW]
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


def plan(repo, steps, *extra, spec=True):
    """pd.cli.run_plan on repo's plan folder with the fake claude taking steps, in this process; spec False leaves
    out --spec."""
    env = {**fake_env(repo, steps), "PYTHONPATH": str(PLUGIN)}
    given = ("--spec", repo / "spec.md") if spec else ()
    args = [str(x) for x in (repo / "plan", *given, "--repo", repo, "--table", TABLE, "--work", repo.parent / "work",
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


def checked(repo):
    """Each phase of plan.json with plan-check --phase's exit status."""
    phases = json.loads((repo / "plan" / "plan.json").read_text())["phases"]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return {p["phase"]: plan_check.main([str(repo / "plan"), "--repo", str(repo), "--spec", str(repo / "spec.md"),
                                             "--phase", p["phase"]]) for p in phases}


def test_run_plan_writes_checked_plan(repo):
    result = plan(repo, FULL)
    assert result.returncode == 0, result.stderr
    assert checked(repo) == {"01": 0, "02": 0}
    assert (repo / "plan" / P1 / "phase.json").exists() and (repo / "plan" / "02-p" / "phase.json").exists()
    runs = planning(repo)["runs"]
    assert len(runs) == len(prompts(repo)) == len(FULL)
    assert [x["result"] for x in runs] == ["accepted"] * len(FULL)
    assert all(x["layer"] in result.stdout and x["role"] in result.stdout and x["model"] in result.stdout
               for x in runs), result.stdout


def test_run_plan_quick_skips_reviews(repo):
    result = plan(repo, QUICK, "--size", "quick")
    assert result.returncode == 0, result.stderr
    assert [x["layer"] for x in planning(repo)["runs"]] == ["plan", "outline", "outline"]
    assert not any(re.search(r"- Layer: (architecture|outline-review)", p) for p in prompts(repo))
    assert checked(repo) == {"01": 0, "02": 0}


def test_run_plan_feed_labels(repo):
    assert plan(repo, QUICK, "--size", "quick").returncode == 0
    lines = (repo.parent / "work" / "feed.log").read_text().splitlines()
    assert [x for x in lines if not re.match(r"^\[[a-z][a-z0-9.-]*-(l|m|h|script)\] ", x)] == []
    labels = {x.split("] ", 1)[0] + "]" for x in lines}
    assert "[driver-script]" in labels and any(x.startswith("[plan-") and x[-3:-1] in ("-l", "-m", "-h") for x in labels)


def test_run_plan_questions_halt_and_resume(repo):
    result = plan(repo, [{"structured": {"questions": [QUESTION]}}])
    assert result.returncode == 10, result.stderr
    asked = json.loads((repo / "plan" / "questions.json").read_text())
    assert (asked["layer"], asked["phase"], asked["stage"]) == ("plan", None, None)
    assert validate(asked["questions"], {**schema("planner"), "$ref": "#/definitions/questions"}) == []
    assert planning(repo)["halt"]
    result = plan(repo, FULL)
    assert result.returncode == 0, result.stderr
    assert "- Layer: plan" in prompts(repo)[0]


def test_layer_change_outside_plan_dir_rejected(repo):
    result = plan(repo, [{**LEVEL1, "files": {"app/outside.txt": "x\n"}}, *FULL])
    assert result.returncode == 0, result.stderr
    assert not (repo / "app" / "outside.txt").exists()
    runs = planning(repo)["runs"]
    assert (runs[0]["layer"], runs[0]["result"], runs[0]["outside"]) == ("plan", "rejected", ["app/outside.txt"])
    assert (runs[1]["layer"], runs[1]["step"]) == ("plan", "retry"), runs
    assert runs[1]["session"] == runs[0]["session"] and runs[1]["tier"] == runs[0]["tier"], runs
    report = plan(repo, [], "--report")
    assert re.search(r"Boundary rejections: 1\b", report.stdout), report.stdout


def test_usage_errors(repo):
    no_spec = plan(repo, [], spec=False)
    assert no_spec.returncode == 2 and "--spec" in no_spec.stderr
    for name in ("models-available.json", "build.json"):
        moved = repo / "plan" / name
        moved.rename(repo / name)
        missing = plan(repo, [])
        assert missing.returncode == 2 and name in missing.stderr, missing.stderr
        (repo / name).rename(moved)
    for key in ("plan_pair", "outline_pair"):
        (repo / "plan" / "build.json").write_text(json.dumps({**BUILD, key: 5}))
        wrong = plan(repo, [])
        assert wrong.returncode == 2 and "build.json" in wrong.stderr and key in wrong.stderr, wrong.stderr


def test_build_finding_citing_a_decision_id_stands_alone(repo):
    finding = {"type": "gap", "when": "build", "phase": "01", "stage": None, "evidence": "D1 leaves the limit open.",
               "recommendation": "Settle it in the outline."}
    result = plan(repo, [LEVEL1, {"structured": {"findings": [finding]}}, *FULL[2:]])
    assert result.returncode == 0, result.stderr
    notes = json.loads((repo / "plan" / P1 / "phase.json").read_text())["brief"]["notes"]
    text = PLANNED["plan.json"]["decisions"][0]["text"]
    assert f'Review round 1, at build: 01: the decision "{text}" leaves the limit open.' in " ".join(notes), notes
    assert checked(repo) == {"01": 0, "02": 0}


def test_outline_sets_depends_on(repo):
    wrong = {**PLANNED["plan.json"], "phases": [{**ph, "depends_on": []} for ph in PLANNED["plan.json"]["phases"]]}
    result = plan(repo, [{"structured": {"plan": wrong}}, *FULL[1:]])
    assert result.returncode == 0, result.stderr
    phases = json.loads((repo / "plan" / "plan.json").read_text())["phases"]
    assert [ph["depends_on"] for ph in phases] == [[], ["01"]]
    assert checked(repo) == {"01": 0, "02": 0}


def test_plan_reader_items(repo):
    """A tracked test file importing phase 01's app/views.py is listed in the plan draft's items step; its affected
    answer adds the file to phase 01 and plan.json's readers, and the draft's prompt lists no items."""
    views_test(repo)
    result = plan(repo, reader_steps(), "--size", "quick")
    assert result.returncode == 0, result.stderr
    assert "- Items:" not in prompts(repo)[0], prompts(repo)[0]
    stored = json.loads((repo / "plan" / "plan.json").read_text())
    assert [(x["id"], x["phase"], x["file"]) for x in stored["readers"]] == [("r1", "01", "tests/test_views.py")]
    assert {"path": "tests/test_views.py", "action": "edit", "lines": "under 30"} in stored["phases"][0]["files"]
    assert planning(repo)["readers"]["plan"] == {"total": 1, "affected": 1}


def views_test(repo):
    """A tracked test file importing phase 01's app/views.py, committed."""
    (repo / "tests").mkdir()
    (repo / "tests" / "test_views.py").write_text("from app.views import login\n\n\ndef test_login():\n    assert login\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "views test")


AFFECTED = {"id": "r1", "verdict": "affected", "reason": "it imports app.views", "command": "",
            "file": "tests/test_views.py"}


def reader_steps():
    """A quick run's steps for a repository with views_test: a plan draft, its items step answering r1 affected, and
    the outlines, phase 01's last stage editing tests/test_views.py."""
    draft, items = {"structured": {"plan": PLANNED["plan.json"]}}, {"structured": {"reader_answers": [AFFECTED]}}
    phase_one = outline(P1)
    stages = phase_one["structured"]["stages"]
    last = stages[-1]["brief"]
    test_file = {"path": "tests/test_views.py", "action": "edit", "role": "imports app.views", "lines": "under 30"}
    stages[-1] = {**stages[-1], "brief": {**last, "files": [*last["files"], test_file]}}
    return [draft, items, phase_one, outline("02-p/")]


def step_prompt(repo, step):
    """The prompt of the first fake claude call of step."""
    return next(p for p in prompts(repo) if f"- Step: {step}" in p)


def test_plan_items_step_lists_readers(repo):
    """O3: the first plan draft names app/views.py, which a tracked test imports; the items step lists r1, its answer
    is stored in plan.json, and the plan is accepted with no retry."""
    views_test(repo)
    result = plan(repo, reader_steps(), "--size", "quick")
    assert result.returncode == 0, result.stderr
    runs = [x for x in planning(repo)["runs"] if x["layer"] == "plan"]
    assert [(x["step"], x["result"]) for x in runs] == [("draft", "drafted"), ("items", "accepted")], runs
    assert not any(p["kind"] == "item-unanswered" for x in runs for p in x["gate"] or []), runs
    asked = step_prompt(repo, "items")
    assert "- Items:" in asked and '"id": "r1"' in asked and "tests/test_views.py" in asked, asked
    stored = json.loads((repo / "plan" / "plan.json").read_text())
    assert [(x["id"], x["file"]) for x in stored["readers"]] == [("r1", "tests/test_views.py")]
    assert stored["reader_answers"] == [AFFECTED]


def candidate_draft():
    """Phase 01's outline draft giving its last stage a retired name and a secret, so routing candidates one-fact and
    band-edge hold for it unanswered; the draft and that stage's id."""
    draft = outline(P1)
    stages = draft["structured"]["stages"]
    last = stages[-1]["brief"]
    stages[-1] = {**stages[-1], "brief": {**last, "load": {**LOAD, "retires": ["old_check"], "semantics": ["secrets"]}}}
    return draft, stages[-1]["id"]


def test_outline_items_step_answers_candidates(repo):
    """O2: phase 01's outline draft gives 01.2 a retired name and a secret, so routing candidates one-fact and
    band-edge hold; the items step lists them as c items of 01.2, and their answers land in 01.2's answers."""
    draft, sid = candidate_draft()
    answers = [{"stage": sid, "candidate": c, "answer": "keep", "reason": "both facts stand"}
               for c in ("one-fact", "band-edge")]
    items = {"structured": {"answers": answers}}
    result = plan(repo, [LEVEL1, draft, items, outline("02-p/")], "--size", "quick")
    assert result.returncode == 0, result.stderr
    asked = step_prompt(repo, "items")
    assert "- Items:" in asked and "one-fact" in asked and f'"stage": "{sid}"' in asked, asked
    stored = json.loads((repo / "plan" / P1 / f"{sid}.json").read_text())["brief"]["answers"]
    assert {(x["candidate"], x["answer"], x["reason"]) for x in stored} == {
        ("one-fact", "keep", "both facts stand"), ("band-edge", "keep", "both facts stand")}
    runs = [x for x in planning(repo)["runs"] if x["layer"] == "outline" and x["phase"] == "01"]
    assert [(x["step"], x["result"]) for x in runs] == [("draft", "drafted"), ("items", "accepted")], runs
    assert not any(p["kind"] == "candidate-unanswered" for p in runs[-1]["gate"] or []), runs


def test_outline_items_step_keep_needs_reason(repo):
    """A keep answer with a blank reason leaves one-fact unanswered and an answer naming the unlisted stage 01.1 is
    dropped: the items run fails with candidate-unanswered, the draft stays drafted, and the retry's questions halt."""
    draft, sid = candidate_draft()
    answers = [{"stage": sid, "candidate": "one-fact", "answer": "keep", "reason": " "},
               {"stage": sid, "candidate": "band-edge", "answer": "keep", "reason": "one contract"},
               {"stage": "01.1", "candidate": "one-fact", "answer": "keep", "reason": "not listed"}]
    asked = {"structured": {"questions": [QUESTION]}}
    result = plan(repo, [LEVEL1, draft, {"structured": {"answers": answers}}, asked], "--size", "quick")
    assert result.returncode == 10, result.stderr
    runs = [x for x in planning(repo)["runs"] if x["layer"] == "outline" and x["phase"] == "01"]
    assert [(x["step"], x["result"]) for x in runs[:2]] == [("draft", "drafted"), ("items", "failed")], runs
    assert [(p["kind"], p["where"]) for p in runs[1]["gate"]] == [("candidate-unanswered", sid)], runs
    assert "one-fact" in runs[1]["gate"][0]["msg"], runs
    first = json.loads((repo / "plan" / P1 / "01.1.json").read_text())["brief"]["answers"]
    assert first == [], first


def test_sessions_deleted_after_accepted_and_halted_runs(repo, monkeypatch):
    """O7: each fake claude call writes a session file under the CLAUDE_CONFIG_DIR it is given; the user's folder
    gets none, and no run's claude-config folder is left after a halted run, an accepted one or a crashed one."""
    user = repo.parent / "user-config"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(user))
    session = 'mkdir -p "$CLAUDE_CONFIG_DIR/projects/repo" && touch "$CLAUDE_CONFIG_DIR/projects/repo/$$.jsonl"'
    crashed = repo / "plan" / "runs" / "plan" / "20261201T000000Z" / "claude-config"
    crashed.mkdir(parents=True)
    (crashed / "left.jsonl").write_text("{}\n")

    def left():
        return [*(repo.parent / "work").rglob("claude-config"), *(repo / "plan").rglob("claude-config")]

    halted = plan(repo, [{"structured": {"questions": [QUESTION]}, "run": [session]}])
    assert halted.returncode == 10, halted.stderr
    assert left() == [] and list(user.rglob("*.jsonl")) == []
    views_test(repo)
    accepted = plan(repo, [{**x, "run": [session]} for x in reader_steps()], "--size", "quick")
    assert accepted.returncode == 0, accepted.stderr
    steps = [(x["step"], x["result"]) for x in planning(repo)["runs"] if x["layer"] == "plan"]
    assert steps[-2:] == [("draft", "drafted"), ("items", "accepted")], steps
    assert left() == [] and list(user.rglob("*.jsonl")) == []


def test_self_hosted_line(tmp_path):
    """The architecture call names each phase before the last that edits a stored format's schema of the tracked
    phased-delivery plugin; the last phase, another plugin's copy and the other layers get no line."""
    root = tmp_path / "tools" / "pd-plugin"
    (root / ".claude-plugin").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "phased-delivery"}))
    (tmp_path / "other" / ".claude-plugin").mkdir(parents=True)
    (tmp_path / "other" / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "other"}))
    stage = "tools/pd-plugin/skills/plan-in-phases/stage.schema.json"
    files = [[{"path": stage}, {"path": "other/skills/plan-in-phases/plan.schema.json"}],
             [{"path": "tools/pd-plugin/skills/plan-in-phases/plan.schema.json"}]]
    phases = [{"phase": f"{i + 1:02d}", "files": f} for i, f in enumerate(files)]
    (tmp_path / "plan").mkdir()
    (tmp_path / "plan" / "plan.json").write_text(json.dumps({"phases": phases}))
    ctx = SimpleNamespace(plan_dir=str(tmp_path / "plan"), top=str(tmp_path))
    assert run_plan_service._self_hosted(ctx, "architecture") == [f"- Self-hosted: phase 01 edits `{stage}`"]
    assert run_plan_service._self_hosted(ctx, "plan") == []


def retries(repo, layer, phase):
    """The planning runs of layer and phase with each one's claude argv, in call order."""
    argvs = [json.loads(line) for line in (repo.parent / "steps.json.calls").read_text().splitlines()]
    runs = planning(repo)["runs"]
    return [(r, a) for r, a in zip(runs, argvs) if (r["layer"], r["phase"]) == (layer, phase)]


def test_retry_resumes_the_failed_session(repo, base, tmp_path):
    """O4: a failed plan and a failed outline step are each retried with step retry, resuming the failed session on
    its model, effort and tier with its problems; the outline retry's draft creates candidates, answered in an items
    step of the same session; three failed plan tries halt plan-failed."""
    planned = PLANNED["plan.json"]
    bad = {"structured": {"plan": {**planned, "phases": [*planned["phases"], planned["phases"][0]]},
                          "reader_answers": []}}
    draft, sid = candidate_draft()
    answers = [{"stage": sid, "candidate": c, "answer": "keep", "reason": "both facts stand"}
               for c in ("one-fact", "band-edge")]
    steps = [bad, LEVEL1, outline("02-p/"), draft, {"structured": {"answers": answers}}, outline("02-p/")]
    result = plan(repo, steps, "--size", "quick")
    assert result.returncode == 0, result.stderr
    for layer, phase, tail in (("plan", None, [("retry", "accepted")]),
                               ("outline", "01", [("retry", "drafted"), ("items", "accepted")])):
        found = retries(repo, layer, phase)
        assert [(r["step"], r["result"]) for r, _ in found] == [("draft", "failed"), *tail], found
        (failed, _), (_, argv) = found[:2]
        assert argv[argv.index("--resume") + 1] == failed["session"] and "- Problems:" in argv[-1]
        assert all(r["session"] == failed["session"] for r, _ in found[1:])
        assert [(r["model"], r["effort"], r["tier"]) for r, _ in found[1:]] == \
            [(failed["model"], failed["effort"], failed["tier"])] * len(tail)
    folders = [p.name.split("-", 1)[1] for p in (repo.parent / "work").iterdir() if p.name.endswith("-retry")]
    assert sorted(folders) == ["outline-01-retry", "plan-retry"], folders
    other = Path(shutil.copytree(base, tmp_path / "other" / "repo", symlinks=True))
    halted = plan(other, [bad, bad, bad], "--size", "quick")
    assert halted.returncode != 0 and planning(other)["halt"]["reason"] == "plan-failed", halted.stderr
    assert [r["step"] for r, _ in retries(other, "plan", None)] == ["draft", "retry", "retry"]


def test_retry_after_an_ended_session_starts_new(repo):
    """A final-check problem sent back to the accepted outline 01 (nothing uses the contract plan.json gives phase 01,
    which the outline gate leaves to the full check) runs a retry with no session to resume: a new session recorded
    as step retry, and no --resume in its claude argv."""
    unused = outline(P1)["structured"]
    stages = [{**s, "brief": {**s["brief"], "uses": []}} for s in unused["stages"]]
    result = plan(repo, [LEVEL1, {"structured": {**unused, "stages": stages}}, outline("02-p/"), outline(P1)],
                  "--size", "quick")
    assert result.returncode == 0, result.stderr
    found = retries(repo, "outline", "01")
    assert [(r["step"], r["result"]) for r, _ in found] == [("draft", "accepted"), ("retry", "accepted")], found
    (first, _), (retry, argv) = found
    assert retry["session"] and retry["session"] != first["session"] and "--resume" not in argv
    assert "- Problems:" in argv[-1]


HELPER = {"kind": "function", "name": "unused_helper", "shape": "unused_helper() -> None", "used_by": []}


def helper_draft():
    """Phase 01's outline draft whose first stage also provides HELPER, which nothing uses."""
    draft = outline(P1)
    stages = draft["structured"]["stages"]
    first = stages[0]["brief"]
    stages[0] = {**stages[0], "brief": {**first, "provides": [*first["provides"], HELPER]}}
    return draft


def test_plan_listed_internal_contract_dropped(repo):
    """O3: a contract plan.json gives phase 01 that no stage uses is deleted from plan.json by the driver at the final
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


def test_unlisted_internal_contract_still_routes_to_outline(repo):
    """An internal problem for a contract only a stage provides leaves plan.json's provides and planning.json's
    dropped as they were and goes back to the outline of phase 01, whose gate reports it before the final check."""
    steps = [{"structured": {"plan": PLANNED["plan.json"], "reader_answers": []}}, helper_draft(), outline(P1),
             outline("02-p/")]
    result = plan(repo, steps, "--size", "quick")
    assert result.returncode == 0, result.stderr
    phases = json.loads((repo / "plan" / "plan.json").read_text())["phases"]
    assert [ph.get("provides") for ph in phases] == [ph.get("provides") for ph in PLANNED["plan.json"]["phases"]]
    assert "dropped" not in planning(repo)
    found = retries(repo, "outline", "01")
    assert [(r["step"], r["result"]) for r, _ in found] == [("draft", "failed"), ("retry", "accepted")], found


def test_found_carries_the_steps_own_session_not_the_exchange():
    """A forked step that ended with no session id of its own has none for a retry to resume, though its exchange
    id (the draft's) is set; resuming that folder would be refused."""
    res = {"result": "error", "outside": [], "folder": "/w/01-plan-retry", "session_id": "draft-id",
           "own_session": None, "output": None}
    assert run_plan_service._found(res)["session"] is None
    assert run_plan_service._found({**res, "own_session": "own-id"})["session"] == "own-id"


def test_quick_run_tells_the_limits_and_a_full_rerun_writes_its_size(repo):
    assert plan(repo, QUICK, "--size", "quick").returncode == 0
    size = json.loads((repo / "plan" / "plan.json").read_text())["size"]
    assert size == {"verdict": "quick", "evidence": ["a shared contract changes", "planned with --size quick"]}
    assert [bool(re.search(r"^- Size: quick", p, re.MULTILINE)) for p in prompts(repo)] == [True, True, True]
    result = plan(repo, [REVIEW] * 3)  # the rerun after a rescore: the reviews the quick run skipped
    assert result.returncode == 0, result.stderr
    assert json.loads((repo / "plan" / "plan.json").read_text())["size"]["verdict"] == "full"
    assert not any("- Size:" in p for p in prompts(repo))


def test_finding_naming_an_unlisted_file_goes_to_a_plan_revise(repo):
    finding = {"type": "load-fact-wrong", "when": "build", "phase": "01", "stage": None, "files": ["spec.md"],
               "evidence": "spec.md quotes the old label.", "recommendation": "List spec.md in phase 01."}
    revised = json.loads(json.dumps(PLANNED["plan.json"]))
    revised["phases"][0]["files"].append({"path": "spec.md", "action": "edit", "lines": "under 30"})
    steps = [LEVEL1, REVIEW, outline(P1), {"structured": {"findings": [finding]}},
             {"structured": {"plan": {**PLANNED["plan.json"]}, "reader_answers": []}},  # forgets the file: gated
             {"structured": {"plan": revised, "reader_answers": []}}, outline(P1), outline("02-p/"), REVIEW]
    result = plan(repo, steps)
    assert result.returncode == 0, result.stderr
    runs = planning(repo)["runs"]
    assert [(x["layer"], x["result"]) for x in runs] == [
        ("plan", "accepted"), ("architecture", "accepted"), ("outline", "accepted"), ("outline-review", "accepted"),
        ("plan", "failed"), ("plan", "accepted"), ("outline", "accepted"), ("outline", "accepted"),
        ("outline-review", "accepted")]
    assert runs[3]["findings"][0]["when"] == "plan"
    assert "spec.md: a review finding needs it" in runs[4]["gate"][0]["msg"]
    calls = prompts(repo)
    assert "spec.md quotes the old label." in calls[4] and "spec.md quotes the old label." in calls[6]
    notes = json.loads((repo / "plan" / P1 / "phase.json").read_text())["brief"].get("notes", [])
    assert not any("spec.md" in n for n in notes), notes


def test_outline_files_request_goes_to_a_plan_revise(repo):
    asked = {"structured": {"files_request": [{"path": "x.py", "why": "The page imports it."}]}}
    revised = json.loads(json.dumps(PLANNED["plan.json"]))
    revised["phases"][0]["files"].append({"path": "x.py", "action": "create", "lines": "under 30"})
    steps = [LEVEL1, asked, LEVEL1,  # the first revise leaves the path unlisted: gated
             {"structured": {"plan": revised, "reader_answers": []}}, outline(P1), outline("02-p/")]
    plan(repo, steps, "--size", "quick")
    assert [(x["layer"], x["phase"], x["result"]) for x in planning(repo)["runs"]] == [
        ("plan", None, "accepted"), ("outline", "01", "files"), ("plan", None, "failed"),
        ("plan", None, "accepted"), ("outline", "01", "accepted"), ("outline", "02", "accepted")]
