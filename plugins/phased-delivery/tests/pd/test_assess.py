"""O2, O3: python3 -m pd.cli.assess_run prints the fact sheet assess-run.py printed, and --fable-rates relearns the
Fable week's rates as its --observed did, writing no observed levels. The old values are captured: what differs from
run to run (times, commits, wall-clock spans) is named by plain()."""
import copy
import dataclasses
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import pytest

from pd.data.plan import RecordedPhase
from pd.render.assess import planning_calls, record_sections, seconds_of
from pd.services.assess import planning_lines, read_recorded, work_text
from test_run_throughs import BUILD_ONE, HAPPY, PHASE, PLAN_DIR, REVISED_NOTHING, drive, git, make_repo, read

PLUGIN = Path(__file__).resolve().parents[2]
# assess-run.py's sheets of the demo phase: not built, halted in its first build, built
SHEETS = (
"""# Assessment facts: Demo

## Plan

- Description: Demo
- Size: full
- Phases built: 0 of 1
- Stages committed: 0 of 2
- 01 Demo: not built

## Time

None.

## Tokens by role

None.

## Failures

None.

## Halts

None.

## Revisions

None.

## Review findings

None.

## Process feedback

None.

## Planning sessions

### Planning

- Sessions: 1, subagent files: 0
- From <time> to <time>

| Source | Model | Effort | Tokens |
|---|---|---|---|
| session | m-a | high | 100 |

### Build session

None.

Plan reviews: 0 rounds

## Planning calls

None.

## Load and routing

None.

## Work by model

None.
""",
"""# Assessment facts: Demo

## Plan

- Description: Demo
- Size: full
- Phases built: 0 of 1
- Stages committed: 0 of 2
- 01 Demo: not built

## Time

- 01 Demo: elapsed <span>, model 0m 4s, checks none, suite none, halt wait none (1 open)

## Tokens by role

| Role | Calls | Tokens | Cost | Unknown tokens | Unknown cost |
|---|---|---|---|---|---|
| build | 1 | 1125 | $0.01 | 0 | 0 |
| prepare | 1 | 1125 | $0.01 | 0 | 0 |

| Model | Effort | Calls | Tokens | Cost | Unknown tokens | Unknown cost |
|---|---|---|---|---|---|---|
| gpt-9-sol | high | 2 | 2250 | $0.02 | 0 | 0 |

## Failures

Attempts by result: error 1
- 01.1 revision 1 attempt 0 (gpt-9-sol high): error: build exit 3

## Halts

- 01 build 01.1: build-error, wait open

## Revisions

- 01 prepare (gpt-9-sol high): unchanged

## Review findings

None.

## Process feedback

None.

## Planning sessions

### Planning

- Sessions: 1, subagent files: 0
- From <time> to <time>

| Source | Model | Effort | Tokens |
|---|---|---|---|
| session | m-a | high | 100 |

### Build session

None.

Plan reviews: 0 rounds

## Planning calls

None.

## Load and routing

### model-c high

- 01.1: dims reasoning 0, span 0, modules 0, context_lines 0, thinking 0, change_lines 15; needs coding:0,comprehension:0,context:0,thinking:0; gpt-9-sol high; not clean; first turn unknown; inputs unknown; context.md read: unknown

Clean first builds by highest need: 0 0 of 1
Clean first builds by routed name: model-c high 0 of 1

- Fable weekly percent, phase 01: 0.00 of its share 4.08
- Fable weekly percent, plan: 0.00 of its share 4.08

## Work by model

Range `<commit>..<commit>`: 0 accepted stages, 0 later fixes.

| Model | Effort | Tool | Stages | First try | Clean | Failed tries | Fixes needed | Tokens spent | Time | Beyond pack | Test runs | Wasted | Per stage | Out tok/s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **All** | | | 0 | 0/0 | 0/0 | 0 | 0 | 0 | 0.0 | 0 | 0 | 0 | | n/a |

### Reruns

None.

### Fixes after acceptance

None.
""",
"""# Assessment facts: Demo

## Plan

- Description: Demo
- Size: full
- Phases built: 1 of 1
- Stages committed: 2 of 2
- 01 Demo: built at <short>

## Time

- 01 Demo: elapsed <span>, model 0m 12s, checks <span>, suite none, halt wait <span>

## Tokens by role

| Role | Calls | Tokens | Cost | Unknown tokens | Unknown cost |
|---|---|---|---|---|---|
| build | 3 | 3375 | $0.03 | 0 | 0 |
| prepare | 1 | 1125 | $0.01 | 0 | 0 |
| review | 2 | 2250 | $0.02 | 0 | 0 |

| Model | Effort | Calls | Tokens | Cost | Unknown tokens | Unknown cost |
|---|---|---|---|---|---|---|
| gpt-9-sol | high | 6 | 6750 | $0.06 | 0 | 0 |

## Failures

Attempts by result: accepted 2, error 1
- 01.1 revision 1 attempt 0 (gpt-9-sol high): error: build exit 3

## Halts

- 01 build 01.1: build-error, wait <span>

## Revisions

- 01 prepare (gpt-9-sol high): unchanged

## Review findings

None.

## Process feedback

None.

## Planning sessions

### Planning

- Sessions: 1, subagent files: 0
- From <time> to <time>

| Source | Model | Effort | Tokens |
|---|---|---|---|
| session | m-a | high | 100 |

### Build session

None.

Plan reviews: 0 rounds

## Planning calls

None.

## Load and routing

### model-c high

- 01.1: dims reasoning 0, span 0, modules 0, context_lines 0, thinking 0, change_lines 15; needs coding:0,comprehension:0,context:0,thinking:0; gpt-9-sol high; not clean; first turn unknown; inputs unknown; context.md read: unknown
- 01.2: dims reasoning 0, span 0, modules 0, context_lines 0, thinking 0, change_lines 15; needs coding:0,comprehension:0,context:0,thinking:0; gpt-9-sol high; clean; first turn unknown; inputs unknown; context.md read: unknown

Clean first builds by highest need: 0 1 of 2
Clean first builds by routed name: model-c high 1 of 2

- Fable weekly percent, phase 01: 0.00 of its share 4.08
- Fable weekly percent, plan: 0.00 of its share 4.08

## Work by model

Range `<commit>..<commit>`: 2 accepted stages, 0 later fixes.

| Model | Effort | Tool | Stages | First try | Clean | Failed tries | Fixes needed | Tokens spent | Time | Beyond pack | Test runs | Wasted | Per stage | Out tok/s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| gpt-9-sol | high | claude-code | 2 | 2/2 | 2/2 | 0 | 0 | 2250 | 0.0 | 0 | 0 | 0 | 1125 | 2 |
| **All** | | | 2 | 2/2 | 2/2 | 0 | 0 | 2250 | 0.0 | 0 | 0 | 0 | | 2 |

### Reruns

None.

### Fixes after acceptance

None.
""",
)


def plain(text):
    """text with what differs from run to run named: times, commits and the spans of wall-clock waits."""
    text = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+Z", "<time>", text)
    text = re.sub(r"[0-9a-f]{40}", "<commit>", text)
    text = re.sub(r"built at [0-9a-f]{7}", "built at <short>", text)
    return re.sub(r"\b(elapsed|checks|wait) \d+m \d+s", r"\1 <span>", text)


def at(t, ms=0):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{ms:03d}Z"


def said(t, text, ms=0):
    return {"type": "user", "timestamp": at(t, ms), "message": {"role": "user", "content": text}}


def answer(t, request, model, tokens, effort="high", text="ok", ms=0):
    """One assistant entry of REQUEST whose usage sums to TOKENS."""
    usage = {"input_tokens": tokens - 3, "output_tokens": 1, "cache_read_input_tokens": 1,
             "cache_creation_input_tokens": 1}
    entry = {"type": "assistant", "timestamp": at(t, ms), "requestId": request,
             "message": {"model": model, "usage": usage, "content": [{"type": "text", "text": text}]}}
    return {**entry, "effort": effort} if effort else entry


def write_jsonl(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join((e if isinstance(e, str) else json.dumps(e)) + "\n" for e in entries))


def tried(model, premium=False):
    return {"revision": 1, "n": 1, "fix": False, "model": model, "effort": "high", "result": "accepted", "why": "",
            "tokens": 10, "cost": 1.0, "premium": premium, "commit": ""}


def write_plan(folder, stages):
    """A plan of one phase 01 holding STAGES ({id: attempts})."""
    plan = {"description": folder.name, "size": {"verdict": "full"},
            "phases": [{"phase": "01", "dir": "01-a", "name": "A"}]}
    files = {"plan.json": plan, "01-a/phase.json": {"brief": {}, "record": {"runs": []}},
             **{f"01-a/{sid}.json": {"brief": {"revision": 1}, "record": {"attempts": a}} for sid, a in stages.items()}}
    for name, doc in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(json.dumps(doc))


def limits(week, hour, resets=1796299200):
    windows = {"seven_day": {"utilization": week, "resetsAt": resets},
               "five_hour": {"utilization": hour, "resetsAt": resets - 1}}
    return {"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": windows}}


def call(model, cost, *events):
    return [{"type": "system", "subtype": "init", "model": model}, *events,
            {"type": "result", "total_cost_usd": cost}]


def pd_assess(*argv):
    return subprocess.run([sys.executable, "-m", "pd.cli.assess_run", *map(str, argv)], check=False,
                          capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(PLUGIN)})


def test_matches_assess_run(tmp_path):
    repo = make_repo(tmp_path)
    plan_dir = repo / PLAN_DIR
    now = int(time.time())
    write_jsonl(tmp_path / "transcripts" / "-proj" / "s1.jsonl",
                [said(now - 3600, f"plan {plan_dir}"), answer(now - 3500, "r1", "m-a", 100)])
    args = (plan_dir, "--repo", repo, "--transcripts", tmp_path / "transcripts")

    def same(expected):
        new = pd_assess(*args)
        assert (new.returncode, new.stderr, plain(new.stdout)) == (0, "", expected)

    same(SHEETS[0])
    assert drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "exit": 3}]).returncode == 10
    same(SHEETS[1])
    result = drive(repo, HAPPY[1:])
    assert result.returncode == 0, result.stdout + result.stderr
    same(SHEETS[2])
    missing = tmp_path / "none"
    new = pd_assess(missing)
    assert new.returncode == 2 and str(missing / "plan.json") in new.stderr


def sections_of(sheet):
    """The eight record sections of a captured sheet, as record_sections returns them: lines, none for "None."."""
    bodies = [part.split("\n\n", 1)[1].rstrip("\n") for part in sheet.split("\n## ")[1:9]]
    return [[] if body == "None." else body.split("\n") for body in bodies]


def untimed(phases, keys, count=None):
    """The phases with keys dropped from the first count attempts of each stage and of the runs, all on None."""
    edited = copy.deepcopy(phases)
    for ph in edited:
        attempts = [s["record"]["attempts"][:count] for s in ph.stages.values()]
        for x in sum(attempts, ph.rec.get("runs", [])[:count]):
            for key in keys:
                x.pop(key, None)
    return edited


def test_record_sections(tmp_path):
    repo = make_repo(tmp_path)
    plan_dir = repo / PLAN_DIR

    def same(phases, expected):
        found = [[plain(line) for line in lines] for lines in record_sections(plan, phases)]
        assert found == expected
        return phases

    def with_lines(sections, index, lines):
        return [lines if i == index else old for i, old in enumerate(sections)]

    plan, phases = read_recorded(str(plan_dir))
    same(phases, sections_of(SHEETS[0]))
    assert drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "exit": 3}]).returncode == 10
    plan, phases = read_recorded(str(plan_dir))
    halted = sections_of(SHEETS[1])
    same(phases, halted)
    before = [dataclasses.replace(ph, rec={k: v for k, v in ph.rec.items() if k != "halts"}) for ph in phases]
    no_halts = with_lines(halted, 1, ["- 01 Demo: elapsed <span>, model 0m 4s, checks none, suite none, halt wait none"])
    same(before, with_lines(no_halts, 4, ["- 01 build 01.1: build-error, wait unknown"]))
    result = drive(repo, HAPPY[1:])
    assert result.returncode == 0, result.stdout + result.stderr
    plan, phases = read_recorded(str(plan_dir))
    built = sections_of(SHEETS[2])
    same(phases, built)
    same(untimed(phases, ["model_seconds", "check_seconds"], 1), with_lines(built, 1, [
        "- 01 Demo: elapsed <span>, model 0m 6s (3 unknown), checks <span>, suite none, halt wait <span>"]))
    same(untimed(phases, ["model_seconds"]), with_lines(built, 1, [
        "- 01 Demo: elapsed <span>, model unknown, checks <span>, suite none, halt wait <span>"]))


def review_transcripts(folder, start, end, plan_dir):
    """The transcripts scenario: a planning session with plan reviews, a later session in the build, one session
    naming another plan."""
    main = folder / "s1.jsonl"
    write_jsonl(main, [answer(start - 7200, "r0", "m-early", 1000), said(start - 3600, "plan docs/plan."),
                       answer(start - 3000, "r1", "m-a", 100), answer(start - 3000, "r1", "m-a", 100),
                       answer(start - 2900, "r2", "m-a", 5, effort=None), "not json",
                       answer(start, "r3", "m-b", 7, ms=500), answer(end + 3600, "r4", "m-a", 9)])
    subs = main.with_suffix("") / "subagents"
    write_jsonl(subs / "agent-r1.jsonl", [said(start - 2000, "Read /x/plan-in-phases/architecture-reviewer.md; plan docs/plan"),
                                          answer(start - 1990, "q1", "m-r", 50, text="Found two.\nVerdict: revise")])
    (subs / "agent-r1.meta.json").write_text(json.dumps({"description": "Plan review 1", "model": "opus",
                                                         "effort": "high"}))
    write_jsonl(subs / "agent-r2.jsonl", [said(start - 1000, f"# Outline reviewer directions\nPlan: {plan_dir}"),
                                          answer(start - 990, "q2", "m-r", 60, text="Fine.\nVerdict: approve")])
    write_jsonl(subs / "agent-other.jsonl", [said(start - 500, "# Architecture reviewer directions\nPlan: docs/other"),
                                             answer(start - 490, "q3", "m-r", 70, text="Verdict: approve")])
    write_jsonl(subs / "agent-early.jsonl", [said(start - 7000, "look around"), answer(start - 6990, "q4", "m-early", 80)])
    write_jsonl(folder / "s2.jsonl", [said(start - 100, "plan docs/plan-other"), answer(start - 90, "x", "m-x", 3)])
    write_jsonl(folder / "s3.jsonl", [answer(start + 1, "y0", "m-c", 11), said(start + 2, "now docs/plan/plan.json"),
                                      answer(start + 3, "y1", "m-c", 13)])


# assess-run.py's Planning sessions lines and work report for the transcripts review_transcripts writes
PLANNING = """### Planning

- Sessions: 1, subagent files: 3
- From <time> to <time>

| Source | Model | Effort | Tokens |
|---|---|---|---|
| session | m-a | high | 100 |
| session | m-a | default | 5 |
| subagent agent-other | m-r | high | 70 |
| subagent agent-r1 | m-r | high | 50 |
| subagent agent-r2 | m-r | high | 60 |

### Build session

- Sessions: 2, subagent files: 0
- From <time> to <time>

| Source | Model | Effort | Tokens |
|---|---|---|---|
| session | m-b | high | 7 |
| session | m-c | high | 13 |

Plan reviews: 2 rounds
1. {T}/-proj/s1/subagents/agent-r1.jsonl: Plan review 1, opus high, tokens 50, Verdict: revise
2. {T}/-proj/s1/subagents/agent-r2.jsonl: unknown, m-r high, tokens 60, Verdict: approve
skipped lines: 1"""
WORK = """## Work by model

Range `<commit>..<commit>`: 0 accepted stages, 0 later fixes.

| Model | Effort | Tool | Stages | First try | Clean | Failed tries | Fixes needed | Tokens spent | Time | Beyond pack | Test runs | Wasted | Per stage | Out tok/s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **All** | | | 0 | 0/0 | 0/0 | 0 | 0 | 0 | 0.0 | 0 | 0 | 0 | | n/a |

### Reruns

None.

### Fixes after acceptance

None."""


def test_planning_lines(tmp_path):
    repo = make_repo(tmp_path)
    plan_dir, transcripts = str(repo / PLAN_DIR), tmp_path / "transcripts"

    def lines():
        _, phases = read_recorded(plan_dir)
        found = planning_lines(phases, plan_dir, str(repo), str(transcripts), None)
        return found, work_text(phases, str(repo))

    assert lines() == ([f"unknown: no transcript under {transcripts} names {plan_dir}"], None)
    assert drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "exit": 3}]).returncode == 10
    phase = read(repo, "phase.json")
    phase["record"]["runs"][0]["seconds"] += 600  # a build session long enough to place entries in
    (repo / PHASE / "phase.json").write_text(json.dumps(phase))
    timed = phase["record"]["runs"] + read(repo, "01.1.json")["record"]["attempts"]
    start = min(seconds_of(x["started"]) for x in timed)
    review_transcripts(transcripts / "-proj", start, max(seconds_of(x["started"]) + x["seconds"] for x in timed),
                       plan_dir)
    git(repo, "commit", "--allow-empty", "-m", "a later plan's work")
    found, work = lines()
    assert plain("\n".join(found).replace(str(transcripts), "{T}")) == PLANNING and plain(work) == WORK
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


def test_fable_rates(tmp_path):
    plans = tmp_path / "plans"
    rate_plans(plans)
    config = Path(os.environ["XDG_CONFIG_HOME"]) / "phased-delivery"
    args = (plans / "one", "--repo", tmp_path, "--transcripts", tmp_path / "none")
    result = pd_assess(*args, "--fable-rates", "--plans", plans)
    assert result.returncode == 0, result.stderr
    # the week moved 3 points on 2 + 2 x 1.4 dollars; assess-run.py's --observed learned these rates from the same plans
    rates = json.loads((config / "fable-week.json").read_text())["rates"]
    assert rates == {"percent_per_usd": pytest.approx(3 / 4.8), "fable_weight": pytest.approx(3.0)}
    assert not list(config.rglob("observed-levels.json"))
    assert [pd_assess(*args, *gone).returncode for gone in (["--observed"], ["--table", "t.json"])] == [2, 2]


def test_bad_phase_file_is_not_plan_json(tmp_path):
    (tmp_path / "01-a").mkdir()
    (tmp_path / "plan.json").write_text(json.dumps({"description": "d", "phases": [
        {"phase": "01", "name": "A", "dir": "01-a"}]}))
    (tmp_path / "01-a" / "phase.json").write_text("{bad")
    result = pd_assess(tmp_path, "--repo", tmp_path, "--transcripts", tmp_path / "none")
    assert result.returncode != 2 and "phase.json" in result.stderr and "cannot read" not in result.stderr


def planning_run(layer, stage, tier, result="accepted", **fields):
    """One planning.json call of layer for stage (None for a phase or plan call) by a model of tier."""
    return {"layer": layer, "phase": "01", "stage": stage, "role": "r", "model": "m", "effort": "high", "tier": tier,
            "tokens": 100, "cache_read": 40, "cost": 0.5, "seconds": 30, "started": at(0), "result": result,
            "gate": None, "findings": None, "outside": [], **fields}


def test_planning_steps_counted_per_layer():
    """O9: a layer's line counts its calls by step; a run without step is a draft."""
    runs = [planning_run("brief", "01.1", 1, "drafted", step="draft"),
            planning_run("brief", "01.1", 1, "failed", step="items"), planning_run("brief", "01.1", 1, step="retry"),
            planning_run("outline", None, 1)]
    lines = planning_calls({"runs": runs, "halt": None, "halts": [], "planned_tiers": {}}, [], {})
    [brief] = [x for x in lines if x.startswith("- Layer brief:")]
    [outline] = [x for x in lines if x.startswith("- Layer outline:")]
    assert "3 calls (draft 1, items 1, retry 1)" in brief and "cost $1.50" in brief, brief
    assert "1 calls (draft 1)" in outline, outline


# assess-run.py's Planning calls lines for the plan test_planning_calls_section records
PLANNING_CALLS = """- architecture 01: r m high, tier 3, 100 tokens, 40 cache read, $0.50, 30s, accepted, 0 findings
- brief 01.1: r m high, tier 0, 100 tokens, 40 cache read, $0.50, 30s, failed, gate 1 problems
- brief 01.1: r m high, tier 1, 100 tokens, 40 cache read, $0.50, 30s, accepted
- brief 01.2: r m high, tier None, ? tokens, 40 cache read, ?, 30s, accepted
- brief 01.2: r m high, tier 1, 100 tokens, 40 cache read, $0.50, 30s, rejected
- Layer architecture: 1 calls (draft 1), tokens 100, cache read 40, cost $0.50, seconds 30
- Layer brief: 4 calls (draft 4), tokens 300 (1 unknown), cache read 160, cost $1.50 (1 unknown), seconds 120
- Boundary rejections: 1
- Item verdicts: candidate keep sonnet high 1, kept kept sonnet high 1
- Tiers as planned: 1: 2; estimated build cost: 4
- Tiers as built: 1: 1, 3: 1
- First-try failures by brief writer's tier: 1: 1 of 1, premium: 0 of 1"""


def test_planning_calls_section(tmp_path):
    offered = [{"id": f"claude-{m}-5-5", "efforts": ["high"]} for m in ("sonnet", "opus")]
    planning = {"runs": [planning_run("architecture", None, 3, findings=[]),
                         planning_run("brief", "01.1", 0, "failed", gate=["x"]), planning_run("brief", "01.1", 1),
                         planning_run("brief", "01.2", None, tokens="unknown", cost="unknown"),
                         planning_run("brief", "01.2", 1, "rejected", outside=["src/x.py"])],
                "halt": None, "halts": [], "planned_tiers": {"1": {"stages": 2, "cost": 4}}}
    repo = make_repo(tmp_path, more={"planning.json": planning, "models-available.json": {
        "tool": "claude", "subagent_model_choice": "allowed", "models": offered}})
    attempts = {"01.1": [{**tried("claude-sonnet-5-5"), "result": "build-error"}], "01.2": [tried("claude-opus-5-5")]}
    for sid, tries in attempts.items():
        doc = read(repo, f"{sid}.json")
        kind, verdict = ("kept", "kept") if sid == "01.1" else ("candidate", "keep")
        answer_ = {"verdict": verdict, "reason": "r", "command": "", "file": "", "model": "sonnet", "effort": "high"}
        items = [{"id": "x1", "kind": kind, "evidence": "e", "rule": "after_run", "file": "", "answer": answer_}]
        (repo / PHASE / f"{sid}.json").write_text(json.dumps({"brief": doc["brief"], "record": {
            "attempts": tries, "items": items}}))
    write_jsonl(tmp_path / "transcripts" / "s1.jsonl", [said(0, f"plan {repo / PLAN_DIR}"), answer(1, "r1", "m-a", 9)])
    found = pd_assess(repo / PLAN_DIR, "--repo", repo, "--transcripts", tmp_path / "transcripts")
    assert found.returncode == 0, found.stderr
    section = found.stdout.split("## Planning calls\n\n")[1].split("\n\n## ")[0]
    assert section == PLANNING_CALLS
    reviews = "Plan reviews: 1 rounds\n1. architecture 01: r m high, tier 3, 100 tokens, 40 cache read, $0.50, 30s, " \
              "accepted, 0 findings\n"
    assert reviews in found.stdout.split("## Planning sessions")[1]
    report = subprocess.run([sys.executable, PLUGIN / "scripts" / "run-plan.py", repo / PLAN_DIR, "--spec",
                             repo / PLAN_DIR / "plan.json", "--report"], check=False, capture_output=True, text=True)
    assert report.returncode == 0, report.stderr
    assert "Planning calls:" in report.stdout and "Boundary rejections: 1" in report.stdout


def test_item_verdicts_by_model():
    """O5: the Planning calls section counts record.items' answers by kind, verdict, model and effort, in place of
    the Kept facts and Candidates lines."""
    def item(id, kind, verdict, model="sonnet"):
        answer = {"verdict": verdict, "reason": "r", "command": "", "file": "", "model": model, "effort": "high"}
        return {"id": id, "kind": kind, "evidence": "e", "rule": "after_run", "file": "", "answer": answer}
    stages = {"01.1": {"brief": {"revision": 1}, "record": {"items": [
                  item("k1", "kept", "kept"), item("k2", "kept", "kept"), item("c1", "candidate", "keep")]}},
              "01.2": {"brief": {"revision": 1}, "record": {"items": [item("k1", "kept", "kept", "opus")]}}}
    phase = RecordedPhase("01", "A", "01-a", {"runs": []}, [], stages, {})
    lines = planning_calls({"runs": [planning_run("brief", "01.1", 1)]}, [phase], {})
    [verdicts] = [x for x in lines if x.startswith("- Item verdicts: ")]
    assert set(verdicts.removeprefix("- Item verdicts: ").split(", ")) == {
        "kept kept sonnet high 2", "candidate keep sonnet high 1", "kept kept opus high 1"}, lines
    assert not any(x.startswith(("- Kept facts:", "- Candidates:")) for x in lines), lines


def test_load_lines_read_inputs_json(tmp_path):
    """O7: the load line takes the inputs' size from inputs.json; an old run folder's sizes and reads are unknown."""
    new, old = tmp_path / "new", tmp_path / "old"
    for plan in (new, old):
        write_plan(plan, {"01.1": [tried("d")]})
        (plan / "runs" / "01-a" / "20261201T000000Z" / "01-build-01.1").mkdir(parents=True)
    folder = "runs/01-a/20261201T000000Z/01-build-01.1"
    (new / folder / "inputs.json").write_text(json.dumps({"sizes": {"prompt": 1234, "reference": None, "handoffs": 0}}))
    (new / folder / "inputs.md").write_text("## Inputs\n")
    (old / folder / "inputs.md").write_text("## Inputs\n")
    (old / folder / "context.md").write_text("# Reference for 01.1\n")
    sheets = [pd_assess(p, "--repo", tmp_path, "--transcripts", tmp_path / "none") for p in (new, old)]
    assert [s.returncode for s in sheets] == [0, 0], [s.stderr for s in sheets]
    assert "; inputs 1234 characters;" in sheets[0].stdout, sheets[0].stdout
    assert "; inputs unknown; context.md read: unknown" in sheets[1].stdout, sheets[1].stdout


@pytest.mark.xfail(strict=True, reason="O11: the fix fork row comes in stage 03.5")
def test_fix_fork_row_in_tokens_by_role(tmp_path):
    """O11: a fix attempt whose session is a fork counts as fix fork, a fix with no session as fix."""
    session = {"id": "b", "mode": "fork", "from": "a", "folder": "f"}
    fixes = [{**tried("m"), "n": 2, "fix": True, "session": session}, {**tried("m"), "n": 3, "fix": True}]
    write_plan(tmp_path, {"01.1": [tried("m"), *fixes]})
    plan, phases = read_recorded(str(tmp_path))
    tokens = record_sections(plan, phases)[2]
    assert any(line.startswith("| fix fork | 1 |") for line in tokens), tokens
    assert any(line.startswith("| fix | 1 |") for line in tokens), tokens
