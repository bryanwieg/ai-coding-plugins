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
