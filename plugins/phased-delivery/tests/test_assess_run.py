import calendar
import json
import subprocess
import sys
import time

from test_run_phase import (BUILD_ONE, BUILD_TWO, FAILED_TWO, PHASE, PLAN, PLAN_DIR, PRACTICE, REVIEW, REVISED_NOTHING,
                            SCRIPTS, STAGES, drive, make_repo, raise_two, read)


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
          "Planning sessions", "Work by model"]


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
    assert "| build | 4 |" in found["Tokens by role"] and "| review | 3 |" in found["Tokens by role"]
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
