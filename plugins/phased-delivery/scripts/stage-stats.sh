#!/bin/sh
# stage-stats.sh [REV-RANGE]: write a Markdown report of the work each model
# did, from implement-in-phases commit trailers (Stage, Fixes-Stage, Tool,
# Model, Effort, Attempt, Tokens, Seconds, Beyond-Pack, Test-Runs,
# Output-Tokens, Model-Seconds, Plan,
# Earlier-Attempt). Run inside the repository; REV-RANGE defaults to HEAD (use
# <start>..HEAD for one plan). Fixes match the stage of their own Plan; commits
# without a Plan trailer match by stage id alone.
#
# Per model and effort:
#   Stages        accepted stages it built
#   First try     of those, accepted on the stage's first dispatch (Attempt 1)
#   Clean         first try and never fixed afterwards: right first time
#   Failed tries  its attempts that failed and were rerun (Earlier-Attempt)
#   Fixes needed  later commits fixing a stage it built (Fixes-Stage)
#   Tokens spent  its builds, failed tries and the fixes it made
#   Time          minutes of its builds, failed tries and the fixes it made
#   Beyond pack   lines its builds and fixes read beyond their context pack
#   Test runs     test runs of its builds and fixes
#   Wasted        tokens of its failed tries
#   Per stage     build tokens per accepted stage
#   Out tok/s     output tokens per second of model (API) time, over its
#                 builds and fixes recorded with both
set -eu
range=${1:-HEAD}

# One line per commit, fields separated by 0x1F; Earlier-Attempt entries by 0x1E.
git log --format='%(trailers:key=Stage,valueonly,separator=%x2C)%x1F%(trailers:key=Fixes-Stage,valueonly,separator=%x2C)%x1F%(trailers:key=Model,valueonly,separator=%x2C)%x1F%(trailers:key=Effort,valueonly,separator=%x2C)%x1F%(trailers:key=Attempt,valueonly,separator=%x2C)%x1F%(trailers:key=Tokens,valueonly,separator=%x2C)%x1F%(trailers:key=Earlier-Attempt,valueonly,separator=%x1E)%x1F%(trailers:key=Tool,valueonly,separator=%x2C)%x1F%s%x1F%h%x1F%(trailers:key=Seconds,valueonly,separator=%x2C)%x1F%(trailers:key=Beyond-Pack,valueonly,separator=%x2C)%x1F%(trailers:key=Test-Runs,valueonly,separator=%x2C)%x1F%(trailers:key=Plan,valueonly,separator=%x2C)%x1F%(trailers:key=Output-Tokens,valueonly,separator=%x2C)%x1F%(trailers:key=Model-Seconds,valueonly,separator=%x2C)' "$range" |
awk -v range="$range" '
  BEGIN { FS = "\037" }
  function key(m, e) { return (m == "" ? "?" : m) " " (e == "" ? "default" : e) }
  function add_tokens(k, t) {
    if (t ~ /^[0-9]+$/) spent[k] += t; else unknown[k]++
  }
  function add_time(k, t) {
    if (t ~ /^[0-9]+$/) secs[k] += t; else untimed[k]++
  }
  function add_measures(k, b, t) {
    if (b ~ /^[0-9]+$/) beyond[k] += b; else unbeyond[k]++
    if (t ~ /^[0-9]+$/) runs[k] += t; else unruns[k]++
  }
  function add_speed(k, o, t) {
    if (o ~ /^[0-9]+$/ && t ~ /^[0-9]+$/) { outt[k] += o; msecs[k] += t }
  }
  function rate(o, t) { return t > 0 ? int(o / t) : "n/a" }
  function tok(n, u) { return n (u ? " (+" u " unknown)" : "") }
  $1 != "" {
    k = key($3, $4); seen[k] = 1; nstages++
    if ($8 != "") tool[k] = $8
    id = $14 SUBSEP $1; stages[k]++; builder[id] = k; byid[$1] = id
    attempt = ($5 == "" ? 1 : $5)
    if (attempt == 1) { first[k]++; firsttry[id] = 1 }
    add_tokens(k, $6); add_time(k, $11); add_measures(k, $12, $13); add_speed(k, $15, $16)
    if ($6 ~ /^[0-9]+$/) { built[k] += $6; counted[k]++ }
    if ($7 != "") {
      n = split($7, entries, "\036")
      for (i = 1; i <= n; i++) {
        split(entries[i], w, " ")
        f = key(w[1], w[2]); seen[f] = 1; failed[f]++
        add_tokens(f, w[3])
        if (w[3] ~ /^[0-9]+$/) wasted[f] += w[3]
        # entries from before Seconds have no "<N>s" word before the why
        timed = (w[4] ~ /^([0-9]+|\?)s$/)
        add_time(f, timed ? substr(w[4], 1, length(w[4]) - 1) : "")
        why = entries[i]; for (j = 1; j <= 3 + timed; j++) sub(/^[^ ]* */, "", why)
        reruns = reruns "- " $1 " accepted from " k " on attempt " attempt \
          "; earlier " f " (" w[3] " tokens): " why "\n"
      }
    }
  }
  $2 != "" {
    k = key($3, $4); seen[k] = 1; if ($8 != "") tool[k] = $8
    add_tokens(k, $6); add_time(k, $11); add_measures(k, $12, $13); add_speed(k, $15, $16)
    nfix++; fixstage[nfix] = $2; fixplan[nfix] = $14; fixby[nfix] = k; fixtok[nfix] = $6
    fixsubj[nfix] = $9; fixhash[nfix] = $10
  }
  END {
    print "## Work by model"
    print ""
    print "Range `" range "`: " nstages + 0 " accepted stages, " nfix + 0 " later fixes."
    print ""
    print "| Model | Effort | Tool | Stages | First try | Clean | Failed tries | Fixes needed | Tokens spent | Time | Beyond pack | Test runs | Wasted | Per stage | Out tok/s |"
    print "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"
    for (i = 1; i <= nfix; i++) {
      fid[i] = (fixplan[i] != "" ? fixplan[i] SUBSEP fixstage[i] : byid[fixstage[i]])
      fixed[fid[i]] = 1
      if (fid[i] in builder) fixes[builder[fid[i]]]++
    }
    for (s in builder) if ((s in firsttry) && !(s in fixed)) cleanc[builder[s]]++
    for (k in seen) {
      split(k, me, " ")
      printf "| %s | %s | %s | %d | %d/%d | %d/%d | %d | %d | %s | %s | %s | %s | %d | %s | %s |\n",
        me[1], me[2], (k in tool ? tool[k] : "-"), stages[k],
        first[k], stages[k], cleanc[k], stages[k], failed[k], fixes[k],
        tok(spent[k] + 0, unknown[k]), tok(sprintf("%.1f", secs[k] / 60), untimed[k]),
        tok(beyond[k] + 0, unbeyond[k]), tok(runs[k] + 0, unruns[k]), wasted[k],
        counted[k] ? int(built[k] / counted[k]) : "n/a", rate(outt[k], msecs[k])
      # int(): some mawk builds read an unset count as a denormal, not 0
      tstages += stages[k]; tfirst += first[k]; tclean += cleanc[k]
      tfailed += failed[k]; tfixes += fixes[k]; tspent += spent[k]
      tunknown += int(unknown[k]); twasted += wasted[k]; tsecs += secs[k]; tuntimed += int(untimed[k])
      tbeyond += beyond[k]; tunbeyond += int(unbeyond[k]); truns += runs[k]; tunruns += int(unruns[k])
      touts += outt[k]; tmsecs += msecs[k]
    }
    printf "| **All** | | | %d | %d/%d | %d/%d | %d | %d | %s | %s | %s | %s | %d | | %s |\n",
      tstages, tfirst, tstages, tclean, tstages, tfailed, tfixes,
      tok(tspent + 0, tunknown), tok(sprintf("%.1f", tsecs / 60), tuntimed),
      tok(tbeyond + 0, tunbeyond), tok(truns + 0, tunruns), twasted + 0, rate(touts, tmsecs)
    print ""
    print "### Reruns"
    print ""
    printf "%s", (reruns == "" ? "None.\n" : reruns)
    print ""
    print "### Fixes after acceptance"
    print ""
    if (!nfix) print "None."
    for (i = 1; i <= nfix; i++)
      printf "- %s (built by %s): %s; by %s, %s tokens [%s]\n", fixstage[i],
        (fid[i] in builder ? builder[fid[i]] : "outside this range"),
        fixsubj[i], fixby[i], (fixtok[i] == "" ? "unknown" : fixtok[i]), fixhash[i]
  }'
