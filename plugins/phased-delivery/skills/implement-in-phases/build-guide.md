# What the driver does: reference

`scripts/run-phase.py` builds one phase. This file describes what it does
at each step, so a halt can be understood; it gives the session nothing to
do. What the session does is in [SKILL.md](SKILL.md): run the driver,
answer its halts, and build a `session_only` stage. The routing rules are in
[model-selection.md](../plan-in-phases/model-selection.md).

```
run-phase.py PHASE_DIR [--repo DIR] [--profiles PATH] [--work DIR]
```

The project's instructions, commit subject suffix, trailers and suite come
from the plan's `build.json`: `{"instructions": [repo-relative paths],
"subject_suffix": str, "trailers": [str], "suite": str}`, every key
required. `suite` is the command that runs the project's whole test suite
from the repository root, or `""` for none. A missing or invalid
`build.json` exits 2 naming the file and the key, before any step.

Exit 0: built. Exit 10: halted, with `{step, stage, reason, detail, next}`
in `record.halt` of the phase's `phase.json`. Exit 2: bad usage. Each run
prints a report: every stage and its status, the review findings and their
outcome, the halt, that Codex is off, a `Time:` line and, for a built
phase, `stage-stats.sh`'s table. The `Time:` line sums the phase's records
by step: builds, fixes, checks, prepare, revise and review, each in minutes
and seconds, leaving out steps with no record and adding `(N unknown)` for
entries recorded without times. The work folder keeps each call's prompt,
output and `report.md` in a numbered folder: it is
`<plan dir>/runs/<phase dir>/<UTC start>/`, which git ignores through
`runs/.gitignore`, unless `--work` names another; the first stderr line
names it, and its `feed.log` keeps all of stderr. While a
call runs, the driver prints its feed to stderr, each line tagged with the
call (`[build-01.2]`): its thinking summaries, messages, tool calls, failed
tool results and result. It also prints a `[driver]` line for each step it
takes (stage build, checks, result, commit, reject, prepare, revise, review, fixes,
finish, halt) and passes through `[check-01.2]` lines for each check's
command, output and exit code, which it gets from `build-check.py record
--live`.

## The parts

- The driver reads each stage's brief from its stage file
  (`<phase dir>/NN.n.json`) and resumes from the records alone: a rerun
  clears the halt and continues with the first step not yet recorded. A
  phase already built is only reported.
- Every model call is a headless `claude` through `scripts/claude-build.sh`,
  at the model, thinking level and cost cap `select-models.py route`
  prints. Version 1 builds with Claude only, as if Codex were off.
- `scripts/build-check.py` keeps the attempts, gates each build, sums the
  premium spend and makes the commits, so nothing is counted or written by
  hand.
- After every model call the driver restores what the call may not change
  in the plan: any `record` (halt `record-changed`), and for a builder or
  fixer also the briefs and any file it added to the plan folder. Only the
  reviser may edit briefs.

`CLAUDE_BUILD_PERMISSIONS` unset gives each call `acceptEdits`: file edits,
and commands the project's allow rules permit. A session already in a
sandbox container may set it to `bypassPermissions` (the ai-coding sandbox
sets it already).

## Start and prepare

Every run starts with `build-check.py start`, which validates the phase.
The first time it writes `start_commit` and the paths already modified
(`preexisting`); on a rerun it adds the paths modified since, other than
stage files and the plan's, so files the user added or edited between runs
are never restored. A brief changed without a higher revision halts
`brief-changed`; any other refusal halts `revise-failed`.

On a phase with no prepare run recorded, the driver then prepares it:

1. runs `select-models.py check <plan>/models.md`; a stale table halts
   `models-stale`;
2. gives [revise-guide.md](revise-guide.md) to a headless reviser at the
   review pair (`route --review`), with "none" as the problem and the
   context pack of every stage of the phase after its inputs, and records
   the run as `prepare` (records from before the rename say `revise`). A report without `Result: revised` or `Result: unchanged` halts
   `escalated`; a revised plan that fails `plan-check.py` halts
   `revise-failed`.

On a rerun before any stage has an attempt it then only runs `plan-check.py`.

## Build each stage

The stages not done are built one at a time in build order (the `order`
chain, ties by id), not id order; a stage marked parallel is not built in
parallel. For each:

1. A `session_only` stage halts `session-only`: the session builds it
   (SKILL.md, "A session-only stage").
2. **Route.** `route` with the brief's `model_basis` scores and
   `build-check.py spend` as `--premium-spent`, moved `--up` one step per
   failed or rejected attempt at the brief's current revision, or `--down`
   one step per budget stop. From $10 of premium spend, builds get no
   premium pair (route does this).
3. **`can-try`.** A pair already tried at this revision, or a stage that has
   both failed and hit its cap, is not dispatched: the stage is revised
   (below).
4. **Dispatch.** [stage-builder.md](stage-builder.md) unchanged, then the
   project instructions, the stage packet (`plan-check.py --packet`), the
   only plan text a builder is given, and the stage's context pack: the
   current lines of the code its brief cites, found by their shows words,
   the citations not found, and the diff of its files since the phase's
   `start_commit`. A fix of a review finding gets the same packet and pack.
   A revise run after a stage failed gets that stage's packet and pack.
   A reopened stage (committed, then its
   brief's revision raised) is rebuilt the same way as a fix, with its
   earlier commit named.
5. **Gate.** `build-check.py record` with the call's exit, tokens and cost:
   - accepted (no changed file outside the brief's `files`, every command
     in its `checks` passed): `build-check.py commit`;
   - failed: the paths outside the stage are restored and the stage is
     routed again;
   - budget stop: the first of a stage at its revision runs the reviser,
     which may split an `internals` stage (revise-guide.md); if it leaves
     the brief unchanged the stage is routed again one step down, and if it
     revises it the new revision is built. A later budget stop at the same
     revision is restored and routed again;
   - stalled (`claude-build.sh` exit 7: no progress for
     `CLAUDE_BUILD_STALL` seconds while the model worked or a command ran):
     the call's folder is kept as `NN-label.stalled-K`, its edits are
     undone and it runs once more in a new folder, not as a try of the
     pair; a second stall halts `stalled`. `claude-build.sh` exit 10 (no
     progress for `CLAUDE_BUILD_TASK_STALL` seconds while a background task
     was listed, or the call's third hung command) halts `stalled` at once,
     with the verdict and the `stall.md` path. This exit 10 is
     `claude-build.sh`'s, kept apart from `run-phase.py`'s own exit 10
     (halted). Each stalled call is recorded with its exit (for a stage, as
     an error attempt), so its cap counts in the premium spend; a stalled
     prepare, exit 7 or 10, does not count as the phase's prepare. This
     holds for every model call, not only builds;
   - error (a build exit other than 0, 7, 8 and 10; not a try of the
     pair): halt `build-error`;
   - the builder's report ends `Result: stopped`: the attempt is rejected
     and the stage revised. A builder that edited the plan is rejected and
     the stage routed again.
6. **Commit.** Only the stage's changed files, with the subject `NN.n
   <title>` and the trailers `stage-stats.sh` reads (Stage, Plan, Tier,
   Tool, Model, Effort, Attempt, Tokens, Cost, Tool-Calls, and an
   Earlier-Attempt per failed, stopped or rejected try, over every
   revision), plus `build.json`'s subject suffix and trailers. The
   commit goes into the stage file's `record` and `phase.md` is
   re-rendered, where the stage then shows as done (in the working tree;
   `finish` commits the plan directory).

**Revising a stage that cannot be built.** The driver restores the working
tree and runs the reviser with the failure as the problem. `revised`: the
raised revision starts the pairs afresh and the stage is built again.
`unchanged`: halt `builder-stopped` when the builder stopped, otherwise
`revise-capped`. A stage revised twice for failures in one run halts
`revise-capped` instead of a third revision. A brief changed without a
higher revision (exit 5 of any `build-check.py` call) halts
`brief-changed`.

A halt during a build restores every uncommitted path but the plan's and
the preexisting ones, so a rerun starts from a clean tree. Any build puts
an earlier `review.json` aside as `review-N.json`, so the phase is reviewed
again.

## When a call stalls

`claude-build.sh` watches each call in one of three states and stops it
after too long without progress. The stopped try's folder (kept as
`NN-label.stalled-K`) holds `stall.md`: line 1 says how long there was no
progress, in which state and under which variable; then the timeline
(start, state changes, last progress per kind), the open tasks, the
builder's last output and what to check.

| State | Exit | Means | Check first |
|---|---|---|---|
| The model works | 7 | No output for `CLAUDE_BUILD_STALL` seconds (default 300): the model or the service hung. | That `claude` works (sign-in, service status). |
| A foreground command runs | 7 | No output for `CLAUDE_BUILD_STALL` + 600 seconds while a command ran. | The command's log under `commands/`: what it last printed. |
| A background task is listed | 10 | No progress for `CLAUDE_BUILD_TASK_STALL` seconds (default 1800) while a task was open. | The open task in `stall.md` and its log under `commands/`. |

A hung command (no output for `CLAUDE_BUILD_TASK_STALL` seconds) is
stopped on its own: it exits 124 with a `[build watchdog] stopped` line on
its stderr and the call goes on. The call's third hung command stops the
call with exit 10.

To watch a call as it runs, `tail -f OUTDIR/live.log`; `progress.log` has
one line per event.

## Review and fix

With every stage committed and no `review.json`, the driver first runs
`build.json`'s `suite` from the repository root (when it is not `""`) and
records the run in `record.suite` of `phase.json` (started, seconds, exit,
head, when); the reviewer is given its result, with the end of its output
when it fails. After the fixes, the suite runs again when a fix was
committed since its last run or that run failed; still failing, it halts
`suite-failed` with its exit and the end of its output.

Then the driver gives
[phase-reviewer.md](phase-reviewer.md) to a new headless reviewer at the
review pair, with the phase's diff from `start_commit`, the preexisting
edits, the stages that have no check commands, a line naming the stage
kinds present in the phase (each level of a joined kind once, in level
order) and, last, the context pack of every stage of the phase, and records
the run. A
review stopped at its cap halts `review-capped`; a missing `review.json` or
one that does not match `review.schema.json` halts `review-invalid`.

Each finding's status is kept in `record.findings` of `phase.json`:

- `remove` and `fix` on a stage of the phase: one fix build per stage, in
  the order of its first finding, with all its findings as the assignment
  (stage-builder.md, "Fixing review findings"), recorded with `--fix` and
  committed with `Fixes-Stage:`; all of them are then marked `fixed`. When
  every one is `local` the small pick is tried first, then the stage's
  routed pair; otherwise only the stage's. A fix that fails its gate,
  stops, edits the plan or changes none of the stage's files halts
  `fix-failed`, naming the stage and its findings.
- `note`: marked `noted`, listed in the reports, and the phase goes on;
  nothing is changed.
- every other finding is marked `asked` and halts `plan-gap` (when one of
  them is a plan gap) or `question`; on the rerun they count as answered.
  A stage the session reopened to answer one is rebuilt first, and the
  phase reviewed again.

## Finish

`build-check.py finish` checks `review.json` and that every stage has a
commit and none is reopened, records the built commit, re-renders
`phase.md` and `plan.md` and commits the plan directory with a `Phase:`
trailer and `build.json`'s trailers; a plan directory git ignores (a plan
kept out of the repository) is left uncommitted. Its refusal halts
`build-error`.

## Premium spend

`build-check.py spend <phase dir>` prints the phase's premium spend: the
cost of every attempt recorded with `--premium`, its cap when the cost is
unknown. The driver passes `--premium` for every run of a pair route marks
premium, the prepare, revise and review runs included.

## Session-only stages

A `session_only` stage, built by the session, is recorded with `--model
orchestrator --effort default --tokens unknown --cost unknown`; `record`
exits 2 for that model on any other stage. When it changed no file in the
repository, `commit` makes an empty commit with its trailers.
