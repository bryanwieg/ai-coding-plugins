#!/bin/bash
# CLAUDE_CODE_SHELL_PREFIX wrapper: runs the string Claude Code passes with bash -c and, for a
# Bash-tool command while CLAUDE_BUILD_COMMANDS names a directory, copies its output to
# CLAUDE_BUILD_COMMANDS/NN.log:
#   -- start <ISO time> <command, newlines as \n, cut to 500 chars>
#   stdout lines as written; stderr lines prefixed "! "
#   -- end <ISO time> exit <N>, or exit 124 (stopped) when the stream module left NN.stop
#   output a background child prints later may follow the end line
# The command runs in a process group of its own, its id in NN.pid; TERM, INT and HUP the
# wrapper gets go to that group.
# Past CLAUDE_BUILD_LOG_CAP bytes the output stops with "-- truncated at the cap", only the
# log's mtime advances while the command prints, and the end line still follows. What Claude
# sees is unchanged.

dir=${CLAUDE_BUILD_COMMANDS:-}
# Only a Bash-tool command sources Claude Code's shell snapshot; hooks and MCP servers do not.
case $1 in
  *shell-snapshots/snapshot-*) [[ -d $dir ]] || exec bash -c "$1" ;;
  *) exec bash -c "$1" ;;
esac

# noclobber opens with O_EXCL, so commands starting together never claim the same number.
set -o noclobber
shopt -s nullglob
logs=("$dir"/*.log)
n=$(( ${#logs[@]} + 1 ))
until log=$(printf '%s/%02d.log' "$dir" "$n"); { : > "$log"; } 2> /dev/null; do
  [[ -e $log ]] || exec bash -c "$1"
  n=$(( n + 1 ))
done

# Claude Code runs the command as `... && eval '<command>' && pwd -P ...`, a quote inside
# written '"'"'; undo that so the header holds the command as the tool_use input does.
rest=${1#*" && eval '"}
command=
while (( ${#command} <= 500 )); do
  part=${rest%%"'"*}
  command+=$part
  rest=${rest:${#part}}
  [[ $rest == "'\"'\"'"* ]] || break
  command+="'"
  rest=${rest:5}
done
shown=${command//$'\n'/\\n}
header="-- start $(date -Iseconds) ${shown:0:500}"
printf '%s\n' "$header" >> "$log"
cap=${CLAUDE_BUILD_LOG_CAP:-52428800}

# Whole lines, so stdout and stderr lines never mix inside one line of the log.
prefix() {
  local line
  while IFS= read -r line || [[ -n $line ]]; do printf '%s%s\n' "$1" "$line"; done
}

# The log's only writer, so the cap counts both streams.
# shortcut: bash reads a pipe a byte at a time (about 1 MB/s), so a command printing faster
# waits on its log; upgrade to a compiled copier if builders print that much.
write_log() {
  # The cap is in bytes, but ${#...} counts characters under a UTF-8 locale.
  local LC_ALL=C
  local size=${#header} line
  while IFS= read -r line; do
    size=$(( size + ${#line} + 1 ))
    (( size > cap )) && break
    printf '%s\n' "$line" >> "$log"
  done
  (( size > cap )) || return 0
  printf -- '-- truncated at the cap\n' >> "$log"
  # dd returns after one read, so a slow printer still moves the mtime, the sign of progress.
  while (( $(dd bs=65536 count=1 2> /dev/null | wc -c) )); do touch "$log"; done
}

exec 5> >(write_log)
writer=$!
# Opened apart from the command: a process substitution in its own redirections stays open
# in it, so a background child would hold the log and the wrapper open.
exec 6> >(tee >(prefix '' >&5)) 7> >(tee >(prefix '! ' >&5) >&2)
# Job control gives the command a process group of its own, which the stream module can stop
# with everything the command left running, without touching claude or the other commands.
set -m
bash -c "$1" >&6 2>&7 5>&- 6>&- 7>&- &
group=$!
set +m
printf '%d\n' "$group" > "${log%.log}.pid"
forward() { signalled=1; kill -s "$1" -- "-$group" 2> /dev/null; }
trap 'forward TERM' TERM
trap 'forward INT' INT
trap 'forward HUP' HUP
# A trapped signal ends the wait early; bash keeps the job's status for the next wait.
until signalled=; wait "$group"; status=$?; [[ -z $signalled ]]; do :; done
exec 5>&- 6>&- 7>&-
# A background child keeps the command's output open; like plain Claude Code, do not wait for
# it, only give the writer a moment to log what the command printed.
# shortcut: output the writer has not logged 1 s after the command's exit lands after the end
# line; upgrade if builders print more than about 1 MB in a command's last second.
for _ in {1..20}; do kill -0 "$writer" 2> /dev/null || break; sleep 0.05; done
stop=${log%.log}.stop
# After the writer, so the stop line is the last on stderr.
[[ -e $stop ]] && cat "$stop" >&2
ended=$( [[ -e $stop ]] && echo '124 (stopped)' || echo "$status" )
printf -- '-- end %s exit %s\n' "$(date -Iseconds)" "$ended" >> "$log"
exit "${ended%% *}"
