import calendar
import json
import os
import subprocess
import sys
import time

import pytest

from test_run_phase import (BUILD_ONE, BUILD_TWO, FAILED_TWO, PHASE, PLAN, PLAN_DIR, PRACTICE, REVIEW, REVISED_NOTHING,
                            SCRIPTS, STAGES, TABLE, drive, make_repo, raise_two, read)


def assess(repo, transcripts):
    result = subprocess.run([sys.executable, SCRIPTS / "assess-run.py", repo / PLAN_DIR, "--repo", repo,
                             "--transcripts", transcripts], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout


def sections(text):
    """{title: body} of the fact sheet's ## sections, in order."""
    parts = text.split("\n## ")[1:]
    return {p.split("\n", 1)[0]: p.split("\n", 1)[1].strip() for p in parts}


TITLES = ["Plan", "Time", "Tokens by role", "Failures", "Halts", "Revisions", "Review findings", "Process feedback",
          "Planning sessions", "Load and routing", "Work by model"]


def test_fact_sheet_of_built_phase(tmp_path):
    repo = make_repo(tmp_path, PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})
    assert drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "exit": 3}]).returncode == 10
    one = {**BUILD_ONE, "report": "Wrote one.\nProcess: the packet missed the test helper\nResult: done"}
    result = drive(repo, [one, FAILED_TWO, raise_two(2), BUILD_TWO, REVIEW, *PRACTICE])
    assert result.returncode == 0, result.stdout + result.stderr
    assert read(repo, "phase.json")["record"]["built"]
    text = assess(repo, tmp_path / "transcripts")
    assert text.startswith("# Assessment facts: Demo\n")
    found = sections(text)
    assert list(found) == TITLES
    assert "- Phases built: 1 of 1" in found["Plan"] and "- Stages committed: 2 of 2" in found["Plan"]
    assert "Attempts by result: accepted 2, error 1, failed 1" in found["Failures"]
    [halt] = found["Halts"].splitlines()
    assert halt.startswith("- 01 build 01.1: build-error, wait ") and ", wait open" not in halt
    assert "- 01.2 built at revision 2: latest revision accepted" in found["Revisions"]
    assert "- 01 revise (gpt-9-sol high): revised" in found["Revisions"]
    assert found["Process feedback"] == "- 01.1 build (gpt-9-sol high): the packet missed the test helper"
    assert "| build | 4 |" in found["Tokens by role"] and "| review | 2 |" in found["Tokens by role"]
    assert found["Work by model"].startswith("Range `") and "2 accepted stages" in found["Work by model"]
    # records from before feedback and halts: no feedback keys, only the single record.halt
    for name in ("01.1.json", "01.2.json", "phase.json"):
        doc = read(repo, name)
        rec = {k: v for k, v in doc["record"].items() if k != "halts"}
        legacy = {**rec, **{key: [{k: v for k, v in x.items() if k != "feedback"} for x in rec[key]]
                            for key in ("attempts", "runs") if key in rec}}
        if name == "phase.json":
            legacy["halt"] = {"step": "build", "stage": "01.1", "reason": "build-error", "detail": "x", "next": None}
        (repo / PHASE / name).write_text(json.dumps({**doc, "record": legacy}))
    old = sections(assess(repo, tmp_path / "transcripts"))
    assert old["Halts"] == "- 01 build 01.1: build-error, wait unknown: x"
    assert old["Process feedback"] == "None."


def test_fact_sheet_of_unbuilt_plan(tmp_path):
    repo = make_repo(tmp_path, PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})
    found = sections(assess(repo, tmp_path / "transcripts"))
    assert list(found) == TITLES
    assert "- 01 Demo: not built" in found["Plan"]
    assert all(found[t] == "None." for t in TITLES if t not in ("Plan", "Planning sessions"))


def seconds(stamp):
    return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))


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


def test_planning_from_transcripts(tmp_path):
    repo = make_repo(tmp_path, PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})
    assert drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "exit": 3}]).returncode == 10
    phase = read(repo, "phase.json")
    phase["record"]["runs"][0]["seconds"] += 600  # a build session long enough to place entries in
    (repo / PHASE / "phase.json").write_text(json.dumps(phase))
    timed = phase["record"]["runs"] + read(repo, "01.1.json")["record"]["attempts"]
    start = min(seconds(x["started"]) for x in timed)
    end = max(seconds(x["started"]) + x["seconds"] for x in timed if "seconds" in x)
    folder = tmp_path / "transcripts" / "-proj"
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
    write_jsonl(subs / "agent-r2.jsonl", [said(start - 1000, f"# Plan reviewer directions\nPlan: {repo / PLAN_DIR}"),
                                          answer(start - 990, "q2", "m-r", 60, text="Fine.\nVerdict: approve")])
    write_jsonl(subs / "agent-other.jsonl", [said(start - 500, "# Plan reviewer directions\nPlan: docs/other"),
                                             answer(start - 490, "q3", "m-r", 70, text="Verdict: approve")])
    write_jsonl(subs / "agent-early.jsonl", [said(start - 7000, "look around"),
                                             answer(start - 6990, "q4", "m-early", 80)])
    write_jsonl(folder / "s2.jsonl", [said(start - 100, "plan docs/plan-other"), answer(start - 90, "x", "m-x", 3)])
    write_jsonl(folder / "s3.jsonl", [answer(start + 1, "y0", "m-c", 11), said(start + 2, "now docs/plan/plan.json"),
                                      answer(start + 3, "y1", "m-c", 13)])
    body = sections(assess(repo, tmp_path / "transcripts"))["Planning sessions"]
    planning, build = body.split("### Build session")
    assert "- Sessions: 1, subagent files: 3" in planning and f"- From {at(start - 3000)} to {at(start - 490)}" in planning
    for row in ("| session | m-a | high | 100 |", "| session | m-a | default | 5 |",
                "| subagent agent-r1 | m-r | high | 50 |", "| subagent agent-other | m-r | high | 70 |"):
        assert row in planning
    assert "- Sessions: 2, subagent files: 0" in build and f"- From {at(start, 500)} to {at(start + 3)}" in build
    assert "| session | m-b | high | 7 |" in build and "| session | m-c | high | 13 |" in build
    assert "Plan reviews: 2 rounds" in build and "skipped lines: 1" in build
    assert f"1. {subs / 'agent-r1.jsonl'}: Plan review 1, opus high, tokens 50, Verdict: revise" in build
    assert f"2. {subs / 'agent-r2.jsonl'}: unknown, m-r high, tokens 60, Verdict: approve" in build
    assert not any(gone in body for gone in ("m-early", "m-x", "agent-early", "| 1000 |", "| 9 |", "| 11 |"))


def test_no_transcripts_unknown(tmp_path):
    repo = make_repo(tmp_path, PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})
    (tmp_path / "empty").mkdir()
    found = sections(assess(repo, tmp_path / "empty"))
    assert found["Planning sessions"] == f"unknown: no transcript under {tmp_path / 'empty'} names {repo / PLAN_DIR}"


def tried(model, result="accepted", fix=False, routed=None, premium=False, cost=1.0):
    entry = {"revision": 1, "n": 1, "fix": fix, "model": model, "effort": "high", "result": result, "why": "",
             "tokens": 10, "cost": cost, "premium": premium, "commit": ""}
    return {**entry, "routed": routed} if routed else entry


def routed(name, comprehension, context=0):
    dims = {"reasoning": 1, "span": 5, "modules": 2, "context_lines": 300, "thinking": 0, "change_lines": 90}
    return {"name": name, "needs": {"coding": 1, "comprehension": comprehension, "context": context, "thinking": 0},
            "dims": dims}


def write_plan(folder, stages, runs=()):
    """A plan of one phase 01 holding STAGES ({id: attempts}) and the phase's RUNS."""
    plan = {"description": folder.name, "size": {"verdict": "full"},
            "phases": [{"phase": "01", "dir": "01-a", "name": "A"}]}
    files = {"plan.json": plan, "01-a/phase.json": {"brief": {}, "record": {"runs": list(runs)}},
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


# assess-run.py --observed still reads the old routing table's rows for the observed levels it writes
ROUTING_TABLE = SCRIPTS.parent / "tests" / "fixtures" / "routing-table.json"


def route(available):
    result = subprocess.run([sys.executable, SCRIPTS / "select-models.py", "route", available, "--role", "build",
                             "--needs", "coding:1,comprehension:2,context:0,thinking:0", "--table", TABLE],
                            capture_output=True, text=True, check=True)
    return json.loads(result.stdout)["name"]


def test_load_section_and_observed(tmp_path):
    plans = tmp_path / "plans"
    d = "Model D (high)"
    # 15 first builds of Model D across two plans: comprehension 2 clean 3 of 5, comprehension 0 clean 10 of 10
    ten = {f"01.{i}": [tried("d", routed=routed(d, 0))] for i in range(1, 6)}
    ten |= {"01.6": [tried("d", "failed", routed=routed(d, 2)), tried("d")],
            "01.7": [tried("d", routed=routed(d, 2)), tried("d", fix=True)],
            "01.8": [tried("d", routed=routed(d, 2))], "01.9": [tried("d", routed=routed(d, 2))],
            "01.10": [tried("d", routed=routed(d, 2, context=1))],
            "01.11": [tried("fable", premium=True, cost=4.0, routed=routed("Model Fable (medium)", 2))],
            "01.12": [tried("old")], "01.13": []}
    review = {**tried("fable", premium=True, cost=2.0), "stage": "review"}
    write_plan(plans / "one", ten, [review])
    write_plan(plans / "two", {f"01.{i}": [tried("d", routed=routed(d, 0))] for i in range(1, 6)})
    run = plans / "one" / "runs" / "01-a" / "20261201T000000Z"
    answer = {"type": "assistant", "message": {"usage": {"input_tokens": 2, "cache_creation_input_tokens": 300,
                                                         "cache_read_input_tokens": 700, "output_tokens": 9}}}
    write_jsonl(run / "01-build-01.1" / "stream.jsonl",
                call("claude-opus-5-5", 2.0, {"type": "assistant", "message": {}}, answer, limits(0.20, 0.10),
                     limits(0.21, 0.12)))
    write_jsonl(run / "02-review" / "stream.jsonl", call("claude-fable-5-2", 2.0, limits(0.21, 0.12),
                                                         limits(0.23, 0.18)))
    # 01.6 read Notes (Read, lines 14-15) and Handoffs (sed, 20-21) of its context.md; 01.7 read none; 01.8 has none
    titles = ["Decisions", "Notes", "Pack", "Handoffs"]
    context = ["# Reference for 01.6", "", *(f"{n}. {t} (line {4 + 4 * n})" for n, t in enumerate(titles, 1)), "",
               *(line for n, t in enumerate(titles, 1) for line in (f"## {n}. {t}", "", f"text {n}", ""))]
    for sid in ("01.6", "01.7", "01.8"):
        folder = run / f"03-build-{sid}"
        folder.mkdir(parents=True)
        (folder / "inputs.md").write_text("x" * 123)
        if sid != "01.8":
            (folder / "context.md").write_text("\n".join(context))
    path = str(run / "03-build-01.6" / "context.md")
    uses = [{"type": "tool_use", "name": "Read", "input": {"file_path": path, "offset": 14, "limit": 2}},
            {"type": "tool_use", "name": "Bash", "input": {"command": f"sed -n 20,21p {path}"}}]
    write_jsonl(run / "03-build-01.6" / "stream.jsonl", [{"type": "assistant", "message": {"content": uses}}])
    # both windows reset inside this run's first call and its second has one reading: nothing here is learned from
    later = plans / "two" / "runs" / "01-a" / "20261202T000000Z"
    write_jsonl(later / "01-build-01.1" / "stream.jsonl",
                call("claude-fable-5-2", 100.0, limits(0.5, 0.5), limits(0.01, 0.9, resets=1796904000)))
    write_jsonl(later / "02-review" / "stream.jsonl", call("claude-opus-5-5", 50.0, limits(0.3, 0.3, resets=1796904000)))
    available = tmp_path / "available.json"
    available.write_text(json.dumps({"tool": "claude-code", "subagent_model_choice": "allowed", "models": [
        {"id": "d", "efforts": ["high"], "match": "Model D"}, {"id": "c", "efforts": ["high"], "match": "Model C"}]}))
    assert route(available) == "model-c high"

    result = subprocess.run([sys.executable, SCRIPTS / "assess-run.py", plans / "one", "--repo", tmp_path,
                             "--transcripts", tmp_path / "none", "--table", ROUTING_TABLE, "--observed"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    found = sections(result.stdout)
    assert list(found) == TITLES
    body = found["Load and routing"]
    assert body.startswith(f"### {d}\n")
    assert ("- 01.1: dims reasoning 1, span 5, modules 2, context_lines 300, thinking 0, change_lines 90; "
            "needs coding:1,comprehension:0,context:0,thinking:0; d high; clean; first turn 1002 tokens; "
            "inputs unknown; context.md read: no file") in body
    assert "- 01.6: dims" in body and ("; d high; not clean; first turn unknown; inputs 123 characters; "
                                       "context.md read: ## 2. Notes, ## 4. Handoffs") in body
    assert "first turn unknown; inputs 123 characters; context.md read: none\n- 01.8" in body
    assert "first turn unknown; inputs 123 characters; context.md read: no file\n- 01.9" in body
    assert "- 01.12: dims unknown; needs unknown; old high; clean; first turn unknown" in body
    assert "### unknown\n\n- 01.12" in body and "01.13" not in body
    assert "Clean first builds by highest need: 0 0 of 0" not in body
    assert "Clean first builds by highest need: 1 5 of 5, 2 4 of 6, unknown 1 of 1" in body
    assert f"Clean first builds by routed name: {d} 8 of 10, Model Fable (medium) 1 of 1, unknown 1 of 1" in body
    # (4 + 2) dollars at the starting 0.10 percent per dollar times the Fable weight 1.4
    assert "- Fable weekly percent, phase 01: 0.84 of its share 4.08" in body
    assert "- Fable weekly percent, plan: 0.84 of its share 4.08" in body

    config = os.environ["XDG_CONFIG_HOME"] + "/phased-delivery"
    levels = json.loads(open(config + "/assessments/observed-levels.json").read())
    assert levels["candidates"] == {"Model D high": {"comprehension": 2, "context": 0, "builds": 15}}
    assert route(available) == "model-c high"  # observed levels no longer route
    rates = json.loads(open(config + "/fable-week.json").read())["rates"]
    # the week moved 3 points on 2 + 2 x 1.4 dollars; the 5-hour window 6 points a Fable dollar, 1 an other dollar
    assert rates == {"percent_per_usd": pytest.approx(3 / 4.8), "fable_weight": pytest.approx(3.0)}
