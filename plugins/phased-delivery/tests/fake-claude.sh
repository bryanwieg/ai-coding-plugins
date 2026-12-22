#!/bin/sh
# fake-claude.sh: stands in for `claude` on PATH in the driver's tests.
#
# FAKE_CLAUDE_PLAN is a file holding a JSON list of steps; each call takes the
# next one, counted by the lines of "$FAKE_CLAUDE_PLAN.calls" (one line of the
# call's arguments as JSON, the prompt it read on stdin last as `--stdin TEXT`,
# is added per call). A step, every field optional:
#   {"files":  {PATH: TEXT},            files to write
#    "brief":  {STAGE_FILE: {FIELD: VALUE}},  fields to set in that stage
#                                       file's brief; its record is kept
#    "report": TEXT,                    the final message (report.md)
#    "run":    [COMMAND],               commands run with sh after the edits; their output goes to stderr
#    "events": [EVENT],                 JSON events printed after the edits, before the sleep
#    "sleep":  SECONDS,                 silence after the edits, before the result
#    "exit":   N,                       the exit status (default 0)
#    "cost":   USD,                     total_cost_usd (default 0.01)
#    "structured": VALUE,               the result event's structured_output, as with --json-schema
#    "cache_read": N}                   the cache read tokens, in the result event's modelUsage
# Paths are relative to the directory claude runs in, the repository. It
# prints one assistant event (a thinking summary and a tool call, for the
# driver's live feed) and the result event the driver parses. A call past the last step
# exits 1 with a message on stderr and nothing printed.
# The driver's probe for --thinking-display: answer as a claude that knows it, without taking a step
# The driver's /usage reading: answer with FAKE_CLAUDE_USAGE (no week line by default), without taking a step
case " $* " in *" /usage "*) printf '%s\n' "${FAKE_CLAUDE_USAGE:-}"; exit 0;; esac
# The driver's sign-in reading: answer as signed in, without taking a step
case " $* " in *" auth status "*) echo '{"loggedIn": true}'; exit 0;; esac
case " $* " in *" --version "*) echo "error: option '--thinking-display <display>' argument is invalid" >&2; exit 1;; esac
# the prompt, in a file: the heredoc below takes stdin next, and one variable or argument holds at most 128 KiB
FAKE_CLAUDE_STDIN=$(mktemp) && cat > "$FAKE_CLAUDE_STDIN" && export FAKE_CLAUDE_STDIN
exec python3 - "$@" <<'PY'
import json, os, subprocess, sys, time, uuid

plan = os.environ["FAKE_CLAUDE_PLAN"]
steps = json.load(open(plan))
with open(plan + ".calls", "a+") as calls:
    calls.seek(0)
    index = len(calls.readlines())
    with open(os.environ["FAKE_CLAUDE_STDIN"]) as prompt:
        calls.write(json.dumps(sys.argv[1:] + ["--stdin", prompt.read()]) + "\n")
    os.unlink(os.environ["FAKE_CLAUDE_STDIN"])
if index >= len(steps):
    sys.exit(f"fake claude: call {index + 1} but the plan has {len(steps)} steps")
step = steps[index]
for path, text in step.get("files", {}).items():
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
for path, fields in step.get("brief", {}).items():
    stage = json.load(open(path))
    with open(path, "w") as f:
        json.dump({**stage, "brief": {**stage["brief"], **fields}}, f, indent=1)
        f.write("\n")
for command in step.get("run", []):
    subprocess.run(["sh", "-c", command], stdout=sys.stderr, check=True)
for event in step.get("events", []):
    print(json.dumps(event), flush=True)
time.sleep(step.get("sleep", 0))
usage = {"input_tokens": 100, "output_tokens": 5, "cache_read_input_tokens": 1000,
         "cache_creation_input_tokens": 20}
print(json.dumps({"type": "assistant", "message": {"content": [
    {"type": "thinking", "thinking": "fake thinking"},
    {"type": "tool_use", "name": "Bash", "input": {"command": "true"}}]}}))
result = {"type": "result", "subtype": "success", "result": step.get("report", ""), "usage": usage,
          "total_cost_usd": step.get("cost", 0.01), "duration_api_ms": 2000}
argv = sys.argv[1:]
# claude's session id: --session-id's, a plain --resume's, a new one for --fork-session, none without persistence
if "--session-id" in argv:
    result["session_id"] = argv[argv.index("--session-id") + 1]
elif "--resume" in argv:
    resumed = argv[argv.index("--resume") + 1]
    result["session_id"] = str(uuid.uuid4()) if "--fork-session" in argv else resumed
if "structured" in step:
    result["structured_output"] = step["structured"]
if "cache_read" in step:
    result["modelUsage"] = {"fake": {"inputTokens": 100, "outputTokens": 5,
                                     "cacheReadInputTokens": step["cache_read"], "cacheCreationInputTokens": 20}}
print(json.dumps(result))
sys.exit(step.get("exit", 0))
PY
