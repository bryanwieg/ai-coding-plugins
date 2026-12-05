"""O2, O3: python3 -m pd.cli.assess_run prints the fact sheet assess-run.py prints, and --fable-rates relearns the
Fable week's rates as its --observed did, writing no observed levels."""
import copy
import dataclasses
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from pd.data.plan import RecordedPhase
from pd.render.assess import record_sections, seconds_of, sheet
from pd.services.assess import planning_lines, read_recorded, work_text
from test_assess_run import answer, at, call, limits, said, tried, write_jsonl, write_plan
from test_run_throughs import BUILD_ONE, HAPPY, PHASE, PLAN_DIR, REVISED_NOTHING, drive, git, make_repo, read

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGIN / "scripts"


def old_module(monkeypatch, name, file):
    """The old script file loaded as a module, its sibling scripts importable."""
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(f"old_{name}", SCRIPTS / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def old_assess(monkeypatch, capsys, *argv):
    """(exit code, stdout, stderr) of assess-run.py's main run with argv."""
    module = old_module(monkeypatch, "assess_run", "assess-run.py")
    monkeypatch.setattr(sys, "argv", ["assess-run.py", *map(str, argv)])
    try:
        code = module.main() or 0
    except SystemExit as e:
        code = e.code
    out = capsys.readouterr()
    return code, out.out, out.err


def pd_assess(*argv):
    return subprocess.run([sys.executable, "-m", "pd.cli.assess_run", *map(str, argv)], capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": str(PLUGIN)})


def test_matches_assess_run(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path)
    plan_dir = repo / PLAN_DIR
    now = int(time.time())
    write_jsonl(tmp_path / "transcripts" / "-proj" / "s1.jsonl",
                [said(now - 3600, f"plan {plan_dir}"), answer(now - 3500, "r1", "m-a", 100)])
    args = (plan_dir, "--repo", repo, "--transcripts", tmp_path / "transcripts")

    def same():
        code, out, err = old_assess(monkeypatch, capsys, *args)
        new = pd_assess(*args)
        assert (code, err) == (0, "") and (new.returncode, new.stdout) == (0, out), new.stderr
        return out

    assert "- 01 Demo: not built" in same()
    assert drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "exit": 3}]).returncode == 10
    assert "build-error" in same()
    result = drive(repo, HAPPY[1:])
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 accepted stages" in same()
    missing = tmp_path / "none"
    code, _, err = old_assess(monkeypatch, capsys, missing)
    new = pd_assess(missing)
    named = str(missing / "plan.json")
    assert code == new.returncode == 2 and named in err and named in new.stderr


def old_bodies(old, plan, phases):
    """The eight record sections as the old module writes them."""
    return [old.plan_section(plan, phases), old.time_section(phases), old.tokens_section(phases),
            old.failures_section(phases), old.halts_section(phases), old.revisions_section(phases),
            old.findings_section(phases), old.feedback_section(phases)]


def untimed(phases, keys, count=None):
    """The phases with keys dropped from the first count attempts of each stage and of the runs, all on None."""
    edited = copy.deepcopy(phases)
    for ph in edited:
        attempts = [s["record"]["attempts"][:count] for s in ph.stages.values()]
        for x in sum(attempts, ph.rec.get("runs", [])[:count]):
            for key in keys:
                x.pop(key, None)
    return edited


def test_record_sections(tmp_path, monkeypatch, capsys):
    old = old_module(monkeypatch, "assess_run", "assess-run.py")
    repo = make_repo(tmp_path)
    plan_dir = repo / PLAN_DIR

    def read():
        plan = json.loads((plan_dir / "plan.json").read_text())
        return plan, [RecordedPhase(**vars(ph)) for ph in old.plan_phases(str(plan_dir))]

    def same(plan, phases):
        found = record_sections(plan, phases)
        assert found == old_bodies(old, plan, phases)
        return found

    assert same(*read())[0][-1] == "- 01 Demo: not built"
    assert drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "exit": 3}]).returncode == 10
    plan, phases = read()
    assert "build-error" in "\n".join(sum(same(plan, phases), []))
    before = [dataclasses.replace(ph, rec={k: v for k, v in ph.rec.items() if k != "halts"}) for ph in phases]
    assert ", wait unknown" in same(plan, before)[4][0]
    result = drive(repo, HAPPY[1:])
    assert result.returncode == 0, result.stdout + result.stderr
    plan, phases = read()
    same(plan, phases)
    assert "unknown), checks" in same(plan, untimed(phases, ["model_seconds", "check_seconds"], 1))[1][0]
    assert "model unknown" in same(plan, untimed(phases, ["model_seconds"]))[1][0]
    args = (plan_dir, "--repo", repo, "--transcripts", tmp_path / "none")
    code, out, _ = old_assess(monkeypatch, capsys, *args)
    bodies = [*old_bodies(old, plan, phases), old.planning_section(phases, str(plan_dir), str(repo), str(args[-1])),
              old.assess_load.load_section(str(plan_dir), phases, str(repo))]
    assert (code, sheet(plan["description"], bodies, old.work_section(phases, str(repo)))) == (0, out)


def review_transcripts(folder, start, end, plan_dir):
    """The old transcripts scenario: a planning session with plan reviews, a later session in the build, one session
    naming another plan."""
    main = folder / "s1.jsonl"
    write_jsonl(main, [answer(start - 7200, "r0", "m-early", 1000), said(start - 3600, "plan docs/plan."),
                       answer(start - 3000, "r1", "m-a", 100), answer(start - 3000, "r1", "m-a", 100),
                       answer(start - 2900, "r2", "m-a", 5, effort=None), "not json",
                       answer(start, "r3", "m-b", 7, ms=500), answer(end + 3600, "r4", "m-a", 9)])
    subs = main.with_suffix("") / "subagents"
    write_jsonl(subs / "agent-r1.jsonl", [said(start - 2000, "Read /x/plan-in-phases/plan-reviewer.md; plan docs/plan"),
                                          answer(start - 1990, "q1", "m-r", 50, text="Found two.\nVerdict: revise")])
    (subs / "agent-r1.meta.json").write_text(json.dumps({"description": "Plan review 1", "model": "opus",
                                                         "effort": "high"}))
    write_jsonl(subs / "agent-r2.jsonl", [said(start - 1000, f"# Plan reviewer directions\nPlan: {plan_dir}"),
                                          answer(start - 990, "q2", "m-r", 60, text="Fine.\nVerdict: approve")])
    write_jsonl(subs / "agent-other.jsonl", [said(start - 500, "# Plan reviewer directions\nPlan: docs/other"),
                                             answer(start - 490, "q3", "m-r", 70, text="Verdict: approve")])
    write_jsonl(subs / "agent-early.jsonl", [said(start - 7000, "look around"), answer(start - 6990, "q4", "m-early", 80)])
    write_jsonl(folder / "s2.jsonl", [said(start - 100, "plan docs/plan-other"), answer(start - 90, "x", "m-x", 3)])
    write_jsonl(folder / "s3.jsonl", [answer(start + 1, "y0", "m-c", 11), said(start + 2, "now docs/plan/plan.json"),
                                      answer(start + 3, "y1", "m-c", 13)])


def test_planning_lines(tmp_path, monkeypatch):
    old = old_module(monkeypatch, "assess_run", "assess-run.py")
    repo = make_repo(tmp_path)
    plan_dir, transcripts = str(repo / PLAN_DIR), tmp_path / "transcripts"

    def same():
        _, phases = read_recorded(plan_dir)
        assert phases == [RecordedPhase(**vars(ph)) for ph in old.plan_phases(plan_dir)]
        found = planning_lines(phases, plan_dir, str(repo), str(transcripts))
        assert found == old.planning_section(phases, plan_dir, str(repo), str(transcripts))
        work = work_text(phases, str(repo))
        assert work == old.work_section(phases, str(repo))
        return found, work

    assert same() == ([f"unknown: no transcript under {transcripts} names {plan_dir}"], None)
    assert drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "exit": 3}]).returncode == 10
    phase = read(repo, "phase.json")
    phase["record"]["runs"][0]["seconds"] += 600  # a build session long enough to place entries in
    (repo / PHASE / "phase.json").write_text(json.dumps(phase))
    timed = phase["record"]["runs"] + read(repo, "01.1.json")["record"]["attempts"]
    start = min(seconds_of(x["started"]) for x in timed)
    review_transcripts(transcripts / "-proj", start, max(seconds_of(x["started"]) + x["seconds"] for x in timed),
                       plan_dir)
    git(repo, "commit", "--allow-empty", "-m", "a later plan's work")
    found, work = same()
    assert found[-3:] == ["1. " + str(transcripts / "-proj/s1/subagents/agent-r1.jsonl") +
                          ": Plan review 1, opus high, tokens 50, Verdict: revise",
                          "2. " + str(transcripts / "-proj/s1/subagents/agent-r2.jsonl") +
                          ": unknown, m-r high, tokens 60, Verdict: approve", "skipped lines: 1"]
    assert f"- From {at(start - 3000)} to {at(start - 490)}" in found
    began = phase["record"]["start_commit"]
    assert f"Range `{began}..{began}`" in work and git(repo, "rev-parse", "HEAD").strip() not in work


def rate_plans(plans):
    """Two plans whose call folders teach the Fable rates; the later run's windows reset inside it."""
    write_plan(plans / "one", {"01.1": [tried("d")]})
    write_plan(plans / "two", {"01.1": [tried("fable", premium=True)]})
    run = plans / "one" / "runs" / "01-a" / "20261201T000000Z"
    write_jsonl(run / "01-build-01.1" / "stream.jsonl",
                call("claude-opus-5-5", 2.0, limits(0.20, 0.10), limits(0.21, 0.12)))
    write_jsonl(run / "02-review" / "stream.jsonl", call("claude-fable-5-2", 2.0, limits(0.21, 0.12),
                                                         limits(0.23, 0.18)))
    later = plans / "two" / "runs" / "01-a" / "20261202T000000Z"
    write_jsonl(later / "01-build-01.1" / "stream.jsonl",
                call("claude-fable-5-2", 100.0, limits(0.5, 0.5), limits(0.01, 0.9, resets=1796904000)))


def test_fable_rates(tmp_path, monkeypatch):
    plans = tmp_path / "plans"
    rate_plans(plans)
    config = Path(os.environ["XDG_CONFIG_HOME"]) / "phased-delivery"
    old_module(monkeypatch, "assess_load", "assess_load.py").relearn([str(plans / "one"), str(plans / "two")])
    old = json.loads((config / "fable-week.json").read_text())["rates"]
    assert old["fable_weight"] == pytest.approx(3.0)
    (config / "fable-week.json").unlink()
    args = (plans / "one", "--repo", tmp_path, "--transcripts", tmp_path / "none")
    result = pd_assess(*args, "--fable-rates", "--plans", plans)
    assert result.returncode == 0, result.stderr
    assert json.loads((config / "fable-week.json").read_text())["rates"] == pytest.approx(old)
    assert not list(config.rglob("observed-levels.json"))
    assert [pd_assess(*args, *gone).returncode for gone in (["--observed"], ["--table", "t.json"])] == [2, 2]


def test_bad_phase_file_is_not_plan_json(tmp_path):
    (tmp_path / "01-a").mkdir()
    (tmp_path / "plan.json").write_text(json.dumps({"description": "d", "phases": [
        {"phase": "01", "name": "A", "dir": "01-a"}]}))
    (tmp_path / "01-a" / "phase.json").write_text("{bad")
    result = pd_assess(tmp_path, "--repo", tmp_path, "--transcripts", tmp_path / "none")
    assert result.returncode != 2 and "phase.json" in result.stderr and "cannot read" not in result.stderr
