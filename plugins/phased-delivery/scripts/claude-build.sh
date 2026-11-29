#!/bin/sh
# claude-build.sh REPO PROMPT MODEL EFFORT BUDGET_USD OUTDIR: build one stage
# headless with claude -p, stopped at a dollar cap.
#
# PROMPT is a file holding stage-builder.md and its inputs, kept outside
# REPO; its text is passed as the prompt. Claude works in REPO with
# thinking summarized in the stream (the hidden --thinking-display flag, when
# this claude has it; headless runs otherwise leave it empty) and every
# installed plugin off except language-server plugins and those named in
# CLAUDE_BUILD_PLUGINS (comma- or space-separated name@marketplace);
# phased-delivery is always off (claude-stream.py settings).
# OUTDIR receives report.md (the final message), stream.jsonl (written as
# the call runs) and stderr.txt.
#
# CLAUDE_BUILD_PERMISSIONS sets the permission mode (default acceptEdits:
# file edits work and commands follow the project's allow rules). A session
# already in a sandbox container sets it to bypassPermissions (the ai-coding
# sandbox image does).
# CLAUDE_BUILD_STALL (seconds, default 900) stops the call when stream.jsonl
# gains no line for that long: a hung call, not a slow one (the longest
# silence in 39 recorded runs was 130 s). Claude runs in its own process
# group (with setsid), so whatever it started is stopped with it, stalled or not.
# Prints "Tokens: N" (input, output, cache read and cache creation, from
# modelUsage, else usage) and
# "Cost: X.XX" (USD), or unknown, for the stage commit.
#
# Exit: 0 built; 2 usage; 7 stalled (stopped after CLAUDE_BUILD_STALL
# seconds without output); 8 the budget was reached; other non-zero: the
# claude exit status. Never commits; the orchestrator does.
set -u
[ $# -eq 6 ] || { sed -n '2,29p' "$0" >&2; exit 2; }
REPO=$1; PROMPT=$2; MODEL=$3; EFFORT=$4; BUDGET=$5; OUT=$6
MODE=${CLAUDE_BUILD_PERMISSIONS:-acceptEdits}
case "$MODE" in
  acceptEdits|bypassPermissions) ;;
  *) echo "CLAUDE_BUILD_PERMISSIONS must be unset or bypassPermissions, not '$MODE'" >&2; exit 2 ;;
esac
STALL=${CLAUDE_BUILD_STALL:-900}
case "$STALL" in
  ''|*[!0-9]*|0) echo "CLAUDE_BUILD_STALL must be a whole number of seconds, not '$STALL'" >&2; exit 2 ;;
esac
mkdir -p "$OUT"
HERE=$(cd "$(dirname "$0")" && pwd) && OUT=$(cd "$OUT" && pwd) || exit 1
SETTINGS=$(python3 "$HERE/claude-stream.py" settings) || exit 1
TEXT=$(cat "$PROMPT") || exit 2
# --thinking-display is undocumented, and claude -p fails on an unknown option: pass it only while
# this claude knows it (it then rejects the invalid value here, naming the option; otherwise --version runs)
THINK=
claude --thinking-display check --version < /dev/null 2>&1 | grep -q -- --thinking-display && THINK=summarized
cd "$REPO" || { printf 'Tokens: unknown\nCost: unknown\n'; exit 1; }
export CLAUDE_BUILD_STALL="$STALL"
exec python3 "$HERE/claude-stream.py" "$OUT" -- claude -p "$TEXT" --model "$MODEL" --effort "$EFFORT" \
  --max-budget-usd "$BUDGET" \
  --settings "$SETTINGS" \
  ${THINK:+--thinking-display "$THINK"} \
  --permission-mode "$MODE" --no-session-persistence \
  --output-format stream-json --verbose \
  --include-partial-messages --forward-subagent-text
