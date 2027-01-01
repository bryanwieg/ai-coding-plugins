import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


from test_run_throughs import BRIEF_REVIEW, BUILD_ONE, HAPPY, PLAN_DIR, REVISED_NOTHING, drive, make_repo

PLUGIN = Path(__file__).resolve().parents[2]
# the value lines of assess-run.py's sheets of the demo phase: not built, halted in its first build, built
SHEETS = (
    [
        "- 01 Demo: not built",
        "- Calls: claude-code 0, codex 0",
        "- Description: Demo",
        "- From <time> to <time>",
        "- Phases built: 0 of 1",
        "- Sessions: 1, subagent files: 0",
        "- Size: full",
        "- Stages committed: 0 of 2",
        "Plan reviews: 0 rounds",
        "| session | m-a | high | 100 |",
    ],
    [
        "- 01 Demo: elapsed <span>, model 0m 4s, checks none, suite none, halt wait none (1 open)",
        "- 01 Demo: not built",
        "- 01 build 01.1: build-error, wait open",
        "- 01 prepare (gpt-9-sol high): unchanged",
        "- 01.1 revision 1 attempt 0 (gpt-9-sol high): error: build exit 3",
        ("- 01.1: dims reasoning 0, span 0, modules 0, context_lines 0, thinking 0, change_lines 0; "
         "needs comprehension:0,context:0,thinking:0; gpt-9-sol high; not clean; "
         "first turn unknown; inputs unknown; context.md read: unknown"),
        "- Boundary rejections: 0",
        "- Calls: claude-code 3, codex 0",
        "- Description: Demo",
        "- Driver briefs: 0 of 2",
        "- First-try failures by brief writer's pick: unknown: 1 of 1",
        "- From <time> to <time>",
        "- Item verdicts: none",
        "- Layer brief-review: 1 calls (draft 1), tokens 1125, cache read 1000, cost $0.01, <seconds>",
        "- Phases built: 0 of 1",
        "- Picks as built: claude-code: unknown: 1",
        "- Picks as planned: none",
        "- Premium weekly percent, phase 01: 0.00 of its share 4.08",
        "- Premium weekly percent, plan: 0.00 of its share 4.08",
        "- Sessions: 1, subagent files: 0",
        "- Size: full",
        "- Stages committed: 0 of 2",
        ("- brief-review 01: pass claude-code gpt-9-sol high, 1125 tokens, 1000 cache read, $0.01, <seconds>, "
         "accepted, 0 findings"),
        "Attempts by result: error 1",
        "Clean first builds by highest need: 0 0 of 1",
        "Clean first builds by routed name: model-c high 0 of 1",
        "Plan reviews: 0 rounds",
        "Range `<commit>..<commit>`: 0 accepted stages, 0 later fixes.",
        "| **All** | | | 0 | 0/0 | 0/0 | 0 | 0 | 0 | 0.0 | 0 | 0 | 0 | | n/a |",
        "| build | 1 | 1125 | $0.01 | 0 | 0 |",
        "| gpt-9-sol | high | 2 | 2250 | $0.02 | 0 | 0 |",
        "| prepare | 1 | 1125 | $0.01 | 0 | 0 |",
        "| session | m-a | high | 100 |",
    ],
    [
        "- 01 Demo: built at <short>",
        "- 01 Demo: elapsed <span>, model 0m 14s, checks <span>, suite none, halt wait <span>",
        "- 01 build 01.1: build-error, wait <span>",
        "- 01 prepare (gpt-9-sol high): unchanged",
        "- 01.1 revision 1 attempt 0 (gpt-9-sol high): error: build exit 3",
        ("- 01.1: dims reasoning 0, span 0, modules 0, context_lines 0, thinking 0, change_lines 0; "
         "needs comprehension:0,context:0,thinking:0; gpt-9-sol high; not clean; "
         "first turn unknown; inputs unknown; context.md read: unknown"),
        ("- 01.2: dims reasoning 0, span 0, modules 0, context_lines 0, thinking 0, change_lines 0; "
         "needs comprehension:0,context:0,thinking:0; gpt-9-sol high; clean; "
         "first turn unknown; inputs unknown; context.md read: unknown"),
        "- Boundary rejections: 0",
        "- Calls: claude-code 8, codex 0",
        "- Description: Demo",
        "- Driver briefs: 0 of 2",
        "- First-try failures by brief writer's pick: unknown: 1 of 2",
        "- From <time> to <time>",
        "- Item verdicts: none",
        "- Layer brief-review: 1 calls (draft 1), tokens 1125, cache read 1000, cost $0.01, <seconds>",
        "- Phases built: 1 of 1",
        "- Picks as built: claude-code: unknown: 2",
        "- Picks as planned: none",
        "- Premium weekly percent, phase 01: 0.00 of its share 4.08",
        "- Premium weekly percent, plan: 0.00 of its share 4.08",
        "- Sessions: 1, subagent files: 0",
        "- Size: full",
        "- Stages committed: 2 of 2",
        ("- brief-review 01: pass claude-code gpt-9-sol high, 1125 tokens, 1000 cache read, $0.01, <seconds>, "
         "accepted, 0 findings"),
        "Attempts by result: accepted 2, error 1",
        "Clean first builds by highest need: 0 1 of 2",
        "Clean first builds by routed name: model-c high 1 of 2",
        "Plan reviews: 0 rounds",
        "Range `<commit>..<commit>`: 2 accepted stages, 0 later fixes.",
        "| **All** | | | 2 | 2/2 | 2/2 | 0 | 0 | 2250 | 0.0 | 0 | 0 | 0 | | 2 |",
        "| build | 3 | 3375 | $0.03 | 0 | 0 |",
        "| gpt-9-sol | high | 7 | 7875 | $0.07 | 0 | 0 |",
        "| gpt-9-sol | high | claude-code | 2 | 2/2 | 2/2 | 0 | 0 | 2250 | 0.0 | 0 | 0 | 0 | 1125 | 2 |",
        "| prepare | 1 | 1125 | $0.01 | 0 | 0 |",
        "| review | 1 | 1125 | $0.01 | 0 | 0 |",
        "| session | m-a | high | 100 |",
        "| stage-review | 2 | 2250 | $0.02 | 0 | 0 |",
    ],
)


def values(text):
    """The lines of a sheet that carry values, sorted: no heading, blank line, `None.` or table header."""
    lines = text.splitlines()
    rule = re.compile(r"\|[ -]*-")
    return sorted(line for i, line in enumerate(lines) if line and not line.startswith("#") and line != "None."
                  and not rule.match(line) and not (i + 1 < len(lines) and rule.match(lines[i + 1])))


def plain(text):
    """text with what differs from run to run named: times, commits and the spans of wall-clock waits."""
    text = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+Z", "<time>", text)
    text = re.sub(r"[0-9a-f]{40}", "<commit>", text)
    text = re.sub(r"built at [0-9a-f]{7}", "built at <short>", text)
    text = re.sub(r"\b(elapsed|checks|wait) \d+m \d+s", r"\1 <span>", text)
    return re.sub(r"\bseconds \d+|\b\d+s(?=, accepted)", "<seconds>", text)


def at(t, ms):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{ms:03d}Z"


def said(t, text):
    return {"type": "user", "timestamp": at(t, 0), "message": {"role": "user", "content": text}}


def answer(t, request, model, tokens):
    """An assistant entry whose usage sums to tokens."""
    usage = {"input_tokens": tokens - 3, "output_tokens": 1, "cache_read_input_tokens": 1,
             "cache_creation_input_tokens": 1}
    return {"type": "assistant", "timestamp": at(t, 0), "requestId": request, "effort": "high",
            "message": {"model": model, "usage": usage, "content": [{"type": "text", "text": "ok"}]}}


def write_jsonl(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join((e if isinstance(e, str) else json.dumps(e)) + "\n" for e in entries))


def tried(model):
    return {"revision": 1, "n": 1, "fix": False, "model": model, "effort": "high", "result": "accepted", "why": "",
            "tokens": 10, "cost": 1.0, "premium": False, "commit": ""}


def write_plan(folder, stages):
    """A plan of one phase 01 holding STAGES ({id: attempts})."""
    plan = {"description": folder.name, "size": {"verdict": "full"},
            "phases": [{"phase": "01", "dir": "01-a", "name": "A"}]}
    files = {"plan.json": plan, "01-a/phase.json": {"brief": {}, "record": {"runs": []}},
             **{f"01-a/{sid}.json": {"brief": {"revision": 1}, "record": {"attempts": a}} for sid, a in stages.items()}}
    for name, doc in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(json.dumps(doc))


def pd_assess(*argv):
    return subprocess.run([sys.executable, "-m", "pd.cli.assess_run", *map(str, argv)], check=False,
                          capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(PLUGIN)})


def test_matches_assess_run(tmp_path):
    repo = make_repo(tmp_path)
    plan_dir = repo / PLAN_DIR
    now = int(time.time())
    write_jsonl(tmp_path / "transcripts" / "-proj" / "s1.jsonl",
                [said(now - 3600, f"plan {plan_dir}"), answer(now - 3500, "r1", "m-a", 100)])
    args = (plan_dir, "--repo", repo, "--transcripts", tmp_path / "transcripts",
            "--codex-sessions", tmp_path / "codex-sessions")

    def same(expected):
        new = pd_assess(*args)
        assert (new.returncode, new.stderr, values(plain(new.stdout))) == (0, "", expected)

    same(SHEETS[0])
    assert drive(repo, [BRIEF_REVIEW, REVISED_NOTHING, {**BUILD_ONE, "exit": 3}]).returncode == 10
    same(SHEETS[1])
    result = drive(repo, HAPPY[2:])
    assert result.returncode == 0, result.stdout + result.stderr
    same(SHEETS[2])
    invalid = pd_assess(*args, "--repo", tmp_path)
    assert invalid.returncode == 2 and f"cannot assess {tmp_path}" in invalid.stderr
    assert "Traceback" not in invalid.stderr
    missing = tmp_path / "none"
    new = pd_assess(missing)
    assert new.returncode == 2 and str(missing / "plan.json") in new.stderr


def test_load_lines_read_inputs_json(tmp_path):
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


def test_findings_of_a_review_file_a_restart_shelved_are_counted(tmp_path):
    """A review restart renames the review file and drops its status entries."""
    plan = tmp_path / "build-plan"
    write_plan(plan, {"01.1": [tried("d")]})
    found = [{"type": "duplication", "action": "refactor"}, {"type": "duplication", "action": "refactor"},
             {"type": "dense", "action": "none"}]
    (plan / "01-a" / "review-structure-1.json").write_text(json.dumps({"findings": found}))
    (plan / "01-a" / "review-structure.json").write_text(json.dumps({"findings": found[2:]}))
    (plan / "01-a" / "review-notes-1.json").write_text(json.dumps({"findings": found}))  # no review file's name
    sheet = pd_assess(plan, "--repo", tmp_path, "--transcripts", tmp_path / "none")
    assert sheet.returncode == 0, sheet.stderr
    assert [line for line in sheet.stdout.splitlines() if line.startswith("- 01 structure")] == [
        "- 01 structure round 1 dense, none, shelved: 1",
        "- 01 structure round 1 duplication, refactor, shelved: 2",
        "- 01 structure round 1 dense, none, unknown: 1"]


def test_findings_a_stage_repair_fixed_are_counted_and_the_stage_is_not_clean(tmp_path):
    """Only an accepted repair's fixed answers count: the first repair failed its gate."""
    plan = tmp_path / "build-plan"
    repair = {**tried("d"), "origin": "stage-repair"}
    write_plan(plan, {"01.1": [tried("d"), {**repair, "result": "failed"}, {**repair, "n": 2}]})
    found = [{"type": "not-done", "action": "fix"}, {"type": "reuse", "action": "fix"}]
    answers = [{"id": "01.1:r1:0", "verdict": "fixed"}, {"id": "01.1:r1:1", "verdict": "disputed"}]
    run = plan / "runs" / "01-a" / "20261201T000000Z"
    for name, report in (("01-stage-review-01.1", {"findings": found[::-1]}),
                         ("02-stage-repair-01.1", {"finding_answers": answers}),
                         ("03-stage-review-01.1", {"findings": found}),
                         ("04-stage-repair-01.1", {"finding_answers": answers})):
        (run / name).mkdir(parents=True)
        (run / name / "report.json").write_text(json.dumps(report))
    sheet = pd_assess(plan, "--repo", tmp_path, "--transcripts", tmp_path / "none")
    assert sheet.returncode == 0, sheet.stderr
    assert [x for x in sheet.stdout.splitlines() if " stage review " in x] == [
        "- 01 01.1 stage review not-done, fix, fixed: 1"]
    assert "; not clean; " in sheet.stdout


def codex_log(path, meta, turns, said_text=None, start=1000):
    """A Codex log: its session_meta, then per turn a turn_context and a token_usage_record of TURNS
    ((turn id, model, effort, input, cached, output))."""
    lines = [{"type": "session_meta", "timestamp": at(start, 0), "payload": meta}]
    if said_text:
        lines.append({"type": "response_item", "timestamp": at(start + 1, 0), "payload": {"text": said_text}})
    for i, (turn, model, effort, inp, cached, out) in enumerate(turns):
        lines.append({"type": "turn_context", "timestamp": at(start + 2 + i, 0),
                      "payload": {"turn_id": turn, "model": model, "effort": effort}})
        lines.append({"type": "token_usage_record", "timestamp": at(start + 2 + i, 5),
                      "payload": {"response_id": f"{turn}-r", "turn_id": turn,
                                  "usage": {"input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out}}})
    write_jsonl(path, lines)


def test_codex_planning_sessions_counted(tmp_path):
    """The driver's own calls log as codex_exec and are no planning sessions."""
    plan = tmp_path / "build-plan"
    write_plan(plan, {"01.1": [tried("d")]})
    logs = tmp_path / "codex" / "2026" / "12" / "01"
    spawn = {"subagent": {"thread_spawn": {"parent_thread_id": "p1"}}}
    codex_log(logs / "a.jsonl", {"id": "p1", "originator": "codex-tui", "source": "cli"},
              [("t1", "gpt-x", "high", 100, 30, 20), ("t2", "gpt-x", "high", 10, 0, 5)], f"plan {plan}")
    codex_log(logs / "sub.jsonl", {"id": "s1", "originator": "codex-tui", "source": spawn},
              [("u1", "gpt-y", "low", 7, 2, 3)], f"plan {plan}", start=1010)
    codex_log(logs / "exec.jsonl", {"id": "e1", "originator": "codex_exec", "source": "exec"},
              [("x1", "gpt-z", "high", 999, 0, 1)], f"plan {plan}")
    codex_log(logs / "other.jsonl", {"id": "o1", "originator": "codex-tui", "source": "cli"},
              [("o1", "gpt-q", "high", 888, 0, 1)], "see /elsewhere")
    run = pd_assess(plan, "--repo", tmp_path, "--transcripts", tmp_path / "none",
                    "--codex-sessions", tmp_path / "codex")
    rows = [line for line in values(run.stdout) if line.startswith(("| session", "| subagent"))]
    assert rows == ["| session | gpt-x | high | 135 |", "| subagent sub | gpt-y | low | 10 |"]
    assert "- Sessions: 1, subagent files: 1" in run.stdout


def test_codex_home_default_logs(tmp_path, monkeypatch):
    plan = tmp_path / "build-plan"
    write_plan(plan, {"01.1": [tried("d")]})
    codex_log(tmp_path / "home" / "sessions" / "a.jsonl", {"id": "p1", "originator": "codex-tui", "source": "cli"},
              [("t1", "gpt-x", "high", 10, 0, 5)], f"plan {plan}")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "home"))
    run = pd_assess(plan, "--repo", tmp_path, "--transcripts", tmp_path / "none")
    assert "| session | gpt-x | high | 15 |" in run.stdout
