#!/bin/sh
# claude-build.sh REPO PROMPT MODEL EFFORT BUDGET_USD OUTDIR [GUIDE]: build
# one stage headless with claude -p, stopped at a dollar cap.
#
# PROMPT is a file holding the call's inputs (with no GUIDE, stage-builder.md
# too), kept outside REPO; claude reads it on stdin, so its size has no
# command-line limit (one argument holds at most 128 KB). GUIDE, when
# given, is a file of fixed directions appended to the system prompt, where
# the prompt cache keeps it across calls; the dynamic system prompt sections
# are always left out so that prefix stays the same. Claude works in REPO with
# thinking summarized in the stream (the hidden --thinking-display flag, when
# this claude has it; headless runs otherwise leave it empty) and every
# installed plugin off except language-server plugins and those named in
# CLAUDE_BUILD_PLUGINS (comma- or space-separated name@marketplace);
# phased-delivery is always off (claude-stream.py settings). Each call gets
# only the built-in tools it uses (Bash, Read, Edit, Write, LSP), no MCP
# servers and no skills or slash commands: the rest of the setup cost about
# 20k tokens a turn unused.
# OUTDIR receives report.md (the final message), stream.jsonl (written as
# the call runs), stderr.txt, live.log (thinking, text and tool calls as
# they arrive: tail -f it to watch the call), progress.log (one line per
# event), commands/NN.log (each command's output, capped at
# CLAUDE_BUILD_LOG_CAP bytes, default 50 MB) and, when the call stalls,
# stall.md. Every file is kept; nothing is cleaned up.
#
# CLAUDE_BUILD_PERMISSIONS sets the permission mode (default acceptEdits:
# file edits work and commands follow the project's allow rules). A session
# already in a sandbox container sets it to bypassPermissions (the ai-coding
# sandbox image does).
# A call is in one of three states: the model works, a foreground command
# runs, or a background task is listed. CLAUDE_BUILD_STALL (seconds,
# default 300) stops the call after that long without progress while the
# model works (600 s longer while a foreground command runs): a hung call,
# not a slow one. CLAUDE_BUILD_TASK_STALL (seconds, default 1800) is that
# limit while a background task is listed, and also each command's limit
# without output: a hung command is stopped on its own (exit 124, with a
# "[build watchdog] stopped" line on its stderr) and the call goes on; the
# third hung command ends the call. Both limits may have decimals (tests
# use short ones). A stopped call leaves OUTDIR/stall.md,
# which says what hung and what to check. Claude runs in its own process
# group (with setsid), so whatever it started is stopped with it, stalled
# or not.
# Prints "Tokens: N" (input, output, cache read and cache creation, from
# modelUsage, else usage), "Cost: X.XX" (USD), "Output-Tokens: N" and
# "Model-Seconds: N" (the call's API time), each or unknown, for the stage commit.
#
# Exit: 0 built; 2 usage; 7 stalled while the model worked or a command ran;
# 10 stalled waiting on a background task, or the third hung command; 8 the
# budget was reached; other non-zero: the claude exit status. Never commits;
# the orchestrator does.
set -u
[ $# -eq 6 ] || [ $# -eq 7 ] || { sed '1d;/^[^#]/,$d' "$0" >&2; exit 2; }
REPO=$1; PROMPT=$2; MODEL=$3; EFFORT=$4; BUDGET=$5; OUT=$6
MODE=${CLAUDE_BUILD_PERMISSIONS:-acceptEdits}
case "$MODE" in
  acceptEdits|bypassPermissions) ;;
  *) echo "CLAUDE_BUILD_PERMISSIONS must be unset or bypassPermissions, not '$MODE'" >&2; exit 2 ;;
esac
STALL=${CLAUDE_BUILD_STALL:-300}
case "$STALL" in
  *[1-9]*) case "$STALL" in *[!0-9.]*|*.*.*|*.) ok=false ;; *) ok=true ;; esac ;;
  *) ok=false ;;
esac
$ok || { echo "CLAUDE_BUILD_STALL must be a positive number of seconds, not '$STALL'" >&2; exit 2; }
TASK_STALL=${CLAUDE_BUILD_TASK_STALL-1800}
case "$TASK_STALL" in
  *[1-9]*) case "$TASK_STALL" in *[!0-9.]*|*.*.*|*.) ok=false ;; *) ok=true ;; esac ;;
  *) ok=false ;;
esac
$ok || { echo "CLAUDE_BUILD_TASK_STALL must be a positive number of seconds, not '$TASK_STALL'" >&2; exit 2; }
mkdir -p "$OUT"
HERE=$(cd "$(dirname "$0")" && pwd) && OUT=$(cd "$OUT" && pwd) || exit 1
SETTINGS=$(python3 "$HERE/claude-stream.py" settings) || exit 1
# claude runs in REPO, so a relative PROMPT must not depend on the caller's directory
[ -r "$PROMPT" ] && PROMPT=$(cd "$(dirname -- "$PROMPT")" && pwd)/$(basename -- "$PROMPT") || exit 2
GUIDE=
if [ $# -eq 7 ]; then
  cat -- "$7" > /dev/null || exit 2
  # claude runs in REPO, so a relative GUIDE must not depend on the caller's directory
  GUIDE=$(cd "$(dirname -- "$7")" && pwd)/$(basename -- "$7")
fi
# --thinking-display is undocumented, and claude -p fails on an unknown option: pass it only while
# this claude knows it (it then rejects the invalid value here, naming the option; otherwise --version runs)
THINK=
claude --thinking-display check --version < /dev/null 2>&1 | grep -q -- --thinking-display && THINK=summarized
cd "$REPO" || { printf 'Tokens: unknown\nCost: unknown\nOutput-Tokens: unknown\nModel-Seconds: unknown\n'; exit 1; }
export CLAUDE_BUILD_STALL="$STALL" CLAUDE_BUILD_TASK_STALL="$TASK_STALL"
exec python3 "$HERE/claude-stream.py" "$OUT" -- claude -p --model "$MODEL" --effort "$EFFORT" \
  --max-budget-usd "$BUDGET" \
  --settings "$SETTINGS" \
  --tools "Bash,Read,Edit,Write,LSP" --strict-mcp-config --disable-slash-commands \
  ${THINK:+--thinking-display "$THINK"} \
  ${GUIDE:+--append-system-prompt-file "$GUIDE"} --exclude-dynamic-system-prompt-sections \
  --permission-mode "$MODE" --no-session-persistence \
  --output-format stream-json --verbose \
  --include-partial-messages --forward-subagent-text < "$PROMPT"
