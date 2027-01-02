---
name: implement-in-phases
description: "Build a written phased plan one phase at a time: run the phase driver (run-phase.py), which prepares the next phase's stage files against the repository, hands its stage briefs to headless builders, gates and commits each stage, then reviews the phase's diff (with model, effort and token trailers); answer each halt it reports, then stop and report. Use whenever the user asks to implement, build, execute, start, continue or resume a phased plan or a numbered phase (\"implement phase 2\", \"build the next phase\", \"continue the plan\", \"start on the plan\"), or when a plan directory of NN-name phase folders (phase.json and stage files) exists and the user wants it built. Requires a complete plan; if phase folders or stage briefs are missing, use plan-in-phases first. Use proactively, without being asked, whenever the work at hand is described by a plan's phase.md files (their header says \"Implement with the implement-in-phases skill\"); never build them without this skill. Never pushes unless asked."
---

# Implement in phases

Companion to [plan-in-phases](../plan-in-phases/SKILL.md). The plan is its
JSON: `plan.json` and, per phase, a folder `NN-name` with `phase.json` and
one stage file `NN.n.json` per stage. Each has a `brief` (the structure,
contracts and stage briefs, written by planning and revising) and a `record`
(written only by the scripts). `plan.md` and each `phase.md` are rendered
from them; never edit a rendered file or a `record` by hand. The implementer
owns how each stage's code works inside its brief. The planner's simplicity
rules apply unchanged.

`scripts/run-phase.py` (the driver, in this plugin, two directories above
this skill's directory) builds a phase: it prepares the phase, routes,
dispatches, gates and commits every stage, after the last one makes one
`test-writer` call that writes the phase's tests ([test-writer.md](test-writer.md))
when the phase has places left in its allowance of new test cases,
runs the review and its fixes
and finishes the phase (a stage that plan-in-phases left as an outline gets its
brief at prepare: the driver writes the brief from the outline with no call
for a stage not of kind `tests` whose files that carry load, any but a
documentation file or one marked `comments_only`, all have `lines` `under 30`,
and a brief call writes any other stage's, in a draft step and then an items
step), each model call a headless `claude`. A brief that fails its gate is retried by
resuming the failed session on the same pick. A fix on the build's model and
effort forks the build's session; a fix on another model starts fresh. The session
runs the driver and answers its halts; it does not dispatch, gate or commit
a stage itself, except a stage whose brief sets `session_only`. What the
driver does at each step is in [build-guide.md](build-guide.md); why it
works this way is in
[structured-implementation-notes.md](structured-implementation-notes.md).

## Before the first phase

A light plan, written by `plan-mode.py light`, is built with the same driver
command on its `01-light` folder. It has no specification, design or docs
phase to read or check, and its halts are answered as for any plan; work that
needs a second stage is planned again as quick with plan-in-phases.

1. Read the project instructions, specification, design and every `phase.md`.
2. Check that all phase folders exist with complete stage briefs. If not, stop
   and complete the plan with plan-in-phases first; implementation never fills
   planning gaps. A last phase of kind `docs` that holds only `phase.json` is
   complete: it is the curator's.
3. Note the starting git state and any edits already present, so they are not
   mistaken for this work. The commit the plan's work starts from is the
   first phase's `record.start_commit` in its `phase.json`, written by
   the driver; the work report counts from it. On resume, rerun the driver:
   it finds where the phase left off from the records.
4. Project rules (testing, size limits, what may be run) apply throughout.
   Writing code gives no permission to run it, and delegating to another agent
   does not lift any rule.
5. The plugin's `Bash` hook (in Codex, once the user has approved it) refuses
   your `git commit` when it would take the branch over its allowance of
   surviving new test cases (2 per phase; outside a phase, none on a branch
   with phase commits, else 2 in total) or when the branch's change holds a
   high finding. On `adds <n> test cases, ...`, remove cases of the tests it
   names until the count is within the allowance. On a `high` line, fix the
   finding. On `test cases not counted or findings not measured: <reason>`,
   remove the cause it gives, then give `git commit` with its message in `-m`
   or `-F <file>`. Before it in the same command only `cd`, `git add` (`-A`,
   `-u`, `.` or paths, no variable or unquoted glob) and `git status`, `diff`,
   `log` and `show` may stand, without a redirect to a file, joined by `&&`,
   `;` or a new line. When `&&` follows one of those four, join a later
   `git add` or `cd` to the commit by `&&` too.

## Each phase

1. **Run the driver** from the repository, for every phase, with this one
   command and nothing added:

   ```
   python3 <plugin>/scripts/run-phase.py <phase dir>
   ```

   `<plugin>` is this plugin's folder, two directories above this skill's.
   The project's instruction files, commit subject annotation and trailers
   come from the plan's `build.json`, which plan-in-phases writes. It prints
   a report and exits 0 (built), 10 (halted) or 2 (bad usage or a missing
   or invalid `build.json`: fix what it names). Exit 2 also means another
   build is running on this working tree: wait for that build's exit, then
   run the command again. Run it as a background
   shell, its output neither redirected nor piped: a phase outlasts a
   foreground command's time limit, and the user watches the live feed on
   its stderr (each call's thinking, messages and tool calls as
   `[<call>-<model>-<l|m|h>]` lines such as `[build-01.2-sonnet-h]`, the
   driver's own steps as `[driver-script]` lines and each stage check's
   command, output and exit as `[check-NN.n-script]` lines) in the tool's
   view of that shell. The
   driver keeps the same feed in `feed.log` in its work folder, named on
   its first stderr line. Do not read the feed into your own context; wait
   for the exit and read the report. Only to investigate a problem, read the
   lines of the call, stage or step concerned, and that call's folder when
   they are not enough.
   Before each call the driver checks the usage and availability of both
   `claude` and `codex` and picks the tool. When one tool is unavailable, the
   driver sends the work to the other. When both are unavailable and either
   has a time it returns at, the driver waits for the earliest. The driver
   undoes a call a tool refuses and runs it again on the other tool.
2. **On exit 10, answer the halt.** Read `record.halt` in the phase's
   `phase.json` (the report prints it too): `step`, `stage`, `reason`,
   `detail` and `next`. Do what `next` says, as the table below expands it,
   then rerun the same command; the rerun clears the halt and resumes from
   the records. Repeat until it exits 0. Never edit a `record`, and never
   build, record or commit a stage that is not `session_only` to get past a
   halt.
3. **On exit 0, report** (below). Never push or publish unless asked.

"Revise" below means: follow [revise-guide.md](revise-guide.md) yourself,
with the halt's detail as the problem; edit the briefs, raise the
`revision` of each changed brief and run `plan-check.py` until it reports no error. A
change that guide does not allow (another phase, `plan.json`, the
specification or the design) is settled with the user first, except on
`practice-unresolved`: there the revision covers the whole plan, every
phase not yet built and `plan.json`, once.

| Reason | What happened | What the session does, then reruns |
| --- | --- | --- |
| `revise-failed` | The revised plan fails `plan-check.py`, or `build-check.py start` refused (a stage's file was already modified). | Revise until the detail's errors are gone, or remove the uncommitted changes from the working tree. |
| `escalated` | The reviser says the problem is above this phase. | **Ask the user**; settle it in the specification, the design or the plan, then revise the stage files to match. |
| `revise-capped` | A stage was revised twice for failures in this run, or its model pairs are used up and the reviser changed nothing, or a blocked try (a check broken by an earlier stage's commit, named in the detail) left the reviser's plan unchanged. | **Ask the user**: go through the stage's attempts and brief with them, then revise the brief and raise its revision. |
| `builder-stopped` | The builder reported the brief cannot be built, and the reviser changed nothing. | Read the detail; revise the brief and raise its revision. |
| `brief-changed` | A brief changed without a higher revision. | Raise the stage's revision, or restore the brief. |
| `record-changed` | A model call changed a record other than only a stage record's `items[].answer`; the driver restored it. | Check the directions named in the detail with the user. |
| `models-stale` | `models.md` no longer matches `models.json` (its `Table:` line holds another fingerprint). | Refresh as [model-selection.md](../plan-in-phases/model-selection.md) says ("Handle what the script reports"). |
| `session-only` | The stage's brief sets `session_only`. | Build, record and commit it yourself ("A session-only stage", below). |
| `build-error` | A call failed for a reason that is not the model's (a service or script error), or a prepare or revise call changed files outside the plan, which the driver put back. A call a tool refuses for usage or sign-in moves to the other tool instead. Or the driver could not keep the user's work apart from a call's: the baseline from before a call could not be taken or put back, the call moved `HEAD` or changed a file git ignores, or a path changed between two calls may be the user's or a call's. The driver then restores and commits nothing more. | Remove the cause in the detail yourself; ask the user only when you cannot. When the detail names a kept folder (`pd-base-*` under the git directory), compare its copies with the named paths before you rerun: `files/<path>` holds the working tree, `staged/<path>` the index where it differed from `HEAD`, `outside/` a plan outside the repository. Put the paths back **with the user**, then delete the folder. For a moved `HEAD`, put `HEAD` back first. For a changed file that git ignores, no copy exists: **ask the user** to put its content back or accept it. For a path of unclear ownership, **ask the user** which content to keep. |
| `no-tool` | Both tools are unavailable and neither has a return time. | Apply a fix named in the detail. |
| `stalled` | A model call made no progress for `CLAUDE_BUILD_STALL` seconds (default 300) while the model worked or a command ran, twice with the other tool out, or for `CLAUDE_BUILD_TASK_STALL` seconds (default 1800) while a background task was listed (the driver's watchdog), which halts at once; the driver undid its edits and kept each stalled try's folder. | Read the try's `stall.md` and follow [build-guide.md](build-guide.md) "When a call stalls"; check that the call's tool (`claude` or `codex`) works (sign-in, service), then rerun. |
| `brief-failed` | A stage the plan holds only as an outline got no brief that passes `plan-check.py` in three tries at prepare (each retry resumes the failed session on the same pick); the detail names the problems. | Settle their cause **with the user** in the specification, the design or the stage's outline, then rerun; the brief is written again. |
| `brief-questions` | The brief call for an outline stage asked questions, written to `questions.json` in the plan folder. | **Ask the user** each question with its options and recommendation, put the answers in the specification, the design or the stage's outline, then rerun; the brief is written again. |
| `review-capped` | The phase review or a stage review's top-up reached its cap. | Tell the user; rerun when they agree. |
| `review-invalid` | Two review attempts failed validation or changed protected paths, or a saved review file failed validation. | Delete any saved review file named as invalid in the detail, then rerun. Rejected phase review replies stay in their call folders. |
| `plan-gap` | A phase review finding is a gap in the plan. One carried from a stage does not halt: it ends as `unresolved`. | Revise the stage files to cover it; a built stage whose revision is raised is rebuilt by the driver. When the revision changes a built stage's behaviour, search every caller of that behaviour and name each in the revised brief, in its files or its behaviour. |
| `question` | A review finding is a question, or a finding carried from a stage turns on a choice the spec leaves open. | **Ask the user**; revise if the answer needs it. |
| `fix-failed` | The fix for a review finding failed. One carried from a stage does not halt: it ends as `unresolved`. | Revise the stage's brief and raise its revision so the driver rebuilds it, or settle the finding with the user. |
| `practice-unresolved` | A stage's measured findings, named in the detail, were not resolved by its builds and revisions. It does not occur when a review fixer names a decision of its phase and the reviser confirms it and changes nothing: those findings are noted. | Revise the whole plan once by [revise-guide.md](revise-guide.md) for those findings, then rerun; if it halts so again on the stage, stop: **the user** reviews the run and the skill. |
| `suite-failed` | build.json's suite still fails after the review's fixes; the detail holds its exit and the end of its output. | Revise the brief of the stage at fault and raise its revision, so the driver rebuilds it and runs the suite and the review again; or, **with the user**, commit a repair or set `suite` to `''`. A rerun without either runs the suite again and halts while it fails. |
| `suite-slow` | The suite hit its 240-second limit and the speed-up failed. The detail names the uncommitted edits left in the tree. | Read the cause in `phase.json`'s `record.speed_ups`. **With the user**, make the suite fit the limit, then commit or remove the named edits. |
| `curate-failed` | The curator's call failed or stopped, or its edits changed code, deleted a file, changed `CONVENTIONS.md`, a plan file or the user's edits, or did not pass the suite or the reader. The driver undid all of them and committed nothing. | Read the detail and the call's folder. Remove the cause when it is outside the call: a service or script error, or a suite that also fails without the edits (repair it **with the user**). The rerun calls the curator again; if it halts so again for the same cause, **ask the user**. |

### A session-only stage

The one stage the session builds. On the `session-only` halt, for the stage
it names:

1. Print its packet: `python3 scripts/plan-check.py <plan dir> --packet
   <NN.n>`. Build from the packet alone, under
   [stage-builder.md](stage-builder.md), like a headless builder.
2. Gate it: `build-check.py record <phase dir> <NN.n> --tool <your tool: claude-code or codex>
   --model orchestrator --effort default --exit 0 --tokens unknown --cost
   unknown` (add `--fix` when the stage already has a commit). Exit 1
   names the files outside the stage or the failing checks: correct the
   work and record again.
3. Commit it: `build-check.py commit <phase dir> <NN.n>` with the same
   `--subject-suffix` and `--extra-trailer`s as the plan's `build.json`. Commit before rerunning: a
   rerun restores uncommitted stage files.

## The phase report

When the driver exits 0, stop and report to the user:

- the driver's report: each stage and where to see it, the review findings
  and their outcome, and the models' work in this phase (the table from
  `scripts/stage-stats.sh`);
- the review's notes (findings marked `noted`): each with why the code is
  kept as it is;
- each finding marked `unresolved`: a stage's review left it open and the phase
  could not settle it within the plan. Give its evidence, the reason of its
  ruling (`stage_answers` in `review.json`) and what was tried
  (`stage_review_findings` in the stage's `record`), and ask what to do;
- every halt of the phase and how it was answered;
- each suite speed-up, including its result, removed tests, unapplied changes and reasons, and the location of any
  test curator call records. The phase totals exclude the test curator's cost;
- what was verified by running something versus only by reading code, and
  what could not be verified;
- plan adjustments made, as recorded in the phase's `notes`;
- which tools built the phase and ran its calls (the report's `Builds:` and
  `Calls:` lines), and why work went to a tool (the feed's choice and `moved`
  lines);
- questions, and the next phase.

A phase left halted for the user is reported the same way, with the halt
and the stages left.

Continue to the next phase only when the user says so; a user stop wins.

## Report the models' work

After the last phase is committed, write `work-report.md` in the plan
directory, commit it with the trailer `Phase: <plan directory>` (unless git
ignores the plan directory or it is outside the repository), and give the user its tables and Reading.

1. Generate it, never by hand: `sh scripts/stage-stats.sh <plan start>..HEAD`.
   Per model and effort it gives stages, first-try and `Clean` counts, failed
   tries, fixes needed, tokens spent and wasted, and tokens per stage, with
   every rerun and fix listed.
2. Add a short **Reading** section judging each candidate by those numbers:
   - **Effectiveness** is the `Clean` rate: stages accepted on the first
     dispatch and never fixed afterwards. Failed tries and fixes needed
     count against it, and so do review findings on its stages.
   - **Cost** is tokens per `Clean` stage, counting wasted tokens and the
     tokens others spent fixing its work.
   - Name what the reruns and fixes had in common (a load fact that was
     wrong, a need set too low, or the kind of mistake), and whether the
     candidate routed for a need should change, citing the counts. Too few stages to judge is a valid
     answer; say how many.
3. List any "unknown" token counts and why they are unknown.
4. Append the planning report, generated too, when run-plan.py planned the
   plan: `python3 scripts/run-plan.py <plan dir> --spec <spec> --report >> work-report.md`
   (run-plan.py requires `--spec` even with `--report`).
   It lists each planning call with its pick, tokens, cost and result, the
   revises after a review, reviewer checks and step-up tries, the
   boundary rejections, candidates, kept facts and the picks as planned.
5. After work-report.md is written and committed, run the assess-delivery
   skill on the plan directory, before the plan's records can be deleted,
   and give the user the assessment's path.

## Corrections

Fix exactly what the user raised. Remove accidental edits rather than expanding
the plan to keep them. If the same point comes back a second time, stop and
discuss the instruction itself; the brief or a rule is probably unclear.
