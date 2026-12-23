# Why implementation uses stage files, a script gate and closed review types

Background for maintainers of this skill; the session and the reviewer
do not need it. Changed 2026-11-24 (plugin 0.11.0; the driver in 0.13.0, below).

## What changed

Planning moved to JSON with a checking script and a closed list of review
finding types (see
[structured-planning-notes.md](../plan-in-phases/structured-planning-notes.md)):
judgment words were replaced by things that can be checked, and the review
stopped ratcheting. implement-in-phases now follows the same pattern:

- **Short SKILL.md, one guide per step.** The 231-line SKILL.md held every
  rule inline; it is now an outline that sends revising to
  revise-guide.md and building to build-guide.md. The rules kept their
  meaning; they moved.
- **Revision as JSON.** Revising a phase ends in `.build/NN-revision.json`:
  each stage's files, the commands that show it is done, and its scores.
  Older phase files differ in layout, and "Done when" is prose, so the
  script reads this file instead of parsing the phase file.
- **A gate the orchestrator cannot argue with.** `build-check.py record`
  fails a build that changed files outside its stage or whose checks fail;
  the orchestrator may still reject a passing build, never accept a
  failing one. Before, acceptance rested on the orchestrator's reading.
- **Bookkeeping in the script.** Attempt counts, Earlier-Attempt lines,
  pairs already tried and the premium spend were kept by hand in Notes
  lines and commit messages, where a slip changes routing (a wrong spend
  lets premium pairs through; a forgotten try gets re-dispatched) and the
  work report. The ledger holds them and `commit` writes the trailers in
  the format `stage-stats.sh` already read.
- **Closed review types.** The phase reviewer reports only untraced
  change, check on internal data, bug, not done, test, assumption, rule
  and unneeded code, as JSON. The open "a simpler structure exists" check
  was dropped: it is the kind of judgment finding that made plan review
  ask for more every round. Unneeded code (unused, unasked-for or
  duplicated) keeps the useful part.

## Why the revision JSON went away (0.12.0)

History: until 0.11.x a revised phase had three homes for a stage: the
`NN-name.md` phase file, the `.build/NN-revision.json` the revise step wrote
from it, and a ledger of attempts beside it in `.build/`. The planning JSON
was deleted once the plan was reported, so a revision edited prose and then
restated it as JSON, and the two could drift apart.

Now the plan's JSON is kept for its whole life (see
[structured-planning-notes.md](../plan-in-phases/structured-planning-notes.md)),
and `build-check.py` takes a phase folder and reads each stage file directly:

- **Revise is an edit of the JSON.** A stage's `files`, `checks` and
  `model_basis` are already in its brief, so the revision JSON and its
  schema had nothing left to say. The reviser edits briefs, raises their
  `revision` and reruns `plan-check.py`.
- **Records beside the briefs.** Each stage file is `{brief, record}`;
  attempts go into the stage's `record`, prepare, review and revise runs into
  `phase.json`'s. Only the scripts write a `record`, so two writers never
  share a part of a file, and status in `phase.md` is rendered from the
  records, never edited.
- **A brief's hash is kept per revision.** A brief edited without a higher
  `revision` is an error (exit 5), and the pairs already tried are counted
  per revision: a changed brief may be tried again on every pair.
- **A built stage can be reopened** by raising its brief's revision; it is
  rebuilt as a fix commit. Freezing built briefs left facts about later
  stages unmovable.
- **Only a `session_only` stage may be recorded as built by the
  orchestrator.** The 0.11.0 validation run below built a stage itself to
  save money; the script now refuses that.
- **One guide for every revision.** revise-guide.md takes the problem as an
  input (none before a phase) and ends in a result line, so a session and a
  headless reviser follow the same rules.

The sections above and below describe 0.11.0 where they name the revision
JSON or the ledger, and the time before the driver where the orchestrator
dispatches, records or commits.

## Decisions worth keeping

- A build exit other than 0 and 8 is `error`, not a try: a service failure
  says nothing about the model, so it neither blocks the pair nor counts
  against it in the work report. A call a tool refuses is recorded as `moved`,
  not as a try, and runs again on the other tool.
- Stage commits hold only the stage's files; the plan directory (the JSON
  with its records, and the rendered files) is committed by `finish`, so
  plan edits mid-phase never fail a gate.
- Files of other stages count as in scope only until those stages are
  committed: parallel stages work, and a committed stage cannot change
  unseen.

## The driver (0.13.0)

Built. Until 0.12.x the session ran
the phase loop itself from SKILL.md and build-guide.md: revise, route,
dispatch, gate, commit, review, finish. `scripts/run-phase.py` now owns
that loop and the session only runs it and answers its halts.

- **Every step is a headless `claude`** through the driver's own `claude` call: the
  reviser (revise-guide.md), each builder and fixer (stage-builder.md) and
  the reviewer (phase-reviewer.md), at the pair and cap `route` prints.
  The session spends no tokens on the loop, and no step can be skipped.
- **A halt is data.** When a step cannot go on, the driver writes
  `{step, stage, reason, detail, next}` into `phase.json`'s record and
  exits 10. The reasons are a closed list, each with a fixed `next`;
  SKILL.md's table says what the session does for each and which ones go
  to the user. A rerun clears the halt and resumes from the records, so a
  usage limit or a crash loses nothing recorded.
- **A builder is given only the stage packet** (`plan-check.py --packet`)
  and its context pack: the phase's role and the stage's brief, with the current
  excerpts of the code it names, nothing of other stages or of any record.
  Its guide, stage-builder.md, comes through the system prompt
  (`--append-system-prompt-file`), where the prompt cache keeps it across calls.
  For builders, fixers, reviews and the other non-planning calls the driver
  sets the 5-minute cache (`CLAUDE_CODE_PROMPT_CACHE_TTL=5m`)
  unless the environment names one (planning calls: see "2026-12-21" below): a call's turns come seconds apart, and
  the 1-hour cache a subscription defaults to bills every write at 2x the
  input rate against 1.25x, which was 18% of plan 4's API-priced cost
  (subscription quota was measured to charge both TTLs alike). It also
  always sets `CLAUDE_CODE_ENTRYPOINT=phased-delivery`: `claude -p`
  without a label was measured to use about 25% more subscription quota.
  A session-only stage is built from the same packet.
- **Model calls cannot change what is not theirs.** The driver takes an
  exact baseline before each try and puts back to it whatever the call's
  role may not leave changed: everything after a refusal or a stall, or by a
  reviewer; the plan and the user's own edits by a builder, fixer or test
  writer; the records and the repository by a reviser. A restore to `HEAD`
  would lose the user's uncommitted work. The answer of a call that
  overstepped is rejected, as build-guide.md ("The parts") says for each
  role; a changed record is a halt. When the driver cannot tell or restore
  what is whose, it stops and writes nothing but the halt.
- **Failures revise, twice at most.** A stage whose pairs are used up, or
  whose builder stopped, goes to the reviser with the failure as the
  problem; after two such revisions in one run the user is asked.
- **Review findings are settled by the driver**: `remove` and `fix` get one
  fix build each; plan gaps and questions halt for the session.
- **Only a session-only stage is built by the session**, and SKILL.md and
  build-guide.md give it no other way to dispatch, gate or commit.
- **The loop is tested offline** with a fake `claude`
  (`tests/test_run_phase.py`).

The driver routes every call to Claude or Codex by the choice, takes a pin
and build.json's `build_tool` as preferences, honours `AI_CLAUDE=off` and
`AI_CODEX=off`, sends work to the other tool while one is out, halts `no-tool`
only when neither can return, and reports the tools in the `Builds:` and
`Calls:` lines. Stages marked parallel are built one after another.

## Measured

One validation run, 2026-11-24: a headless Opus session at medium thinking
(`--max-budget-usd 2.40`, the branch's plugin only, Opus and Haiku offered)
implemented the builder eval task `p2-multistep` as a one-phase plan in a
git copy of the eval repository.

- **Result:** the task's files, copied onto a fresh eval repository, pass
  the hidden check (`RESULT pass`). Cost $0.84: $0.54 for the session (15
  turns) and $0.30 for the review on Opus high (248k tokens, no findings).
- **The script path was followed end to end:** the session wrote a
  revision JSON with five real check commands (the test suite, the
  behaviour cases, an unchanged selector output, the doc sentence, the new
  test), ran `start`, `record` (accepted), `commit` (stage trailers),
  recorded the review with `--premium`, and ran `finish` (`Status: built`)
  and the work report.
- **Where it bent the rules:** it built the `small` stage itself instead of
  dispatching the routed Opus medium build ($1.60 cap), and ran the review
  with a $1.50 cap instead of route's $4.00, both because its own $2.40
  session cap could not cover them. Both are recorded in the phase Notes.
  The lesson is about the run's setup, not the skill: a session capped
  below the caps it must pay for will economize. Nothing the script gates
  was skipped.
- **Not exercised:** `can-try` and a headless stage build (the session
  built the stage itself), a failing build, a retry or a budget stop (the
  stage passed first time), Codex, and check commands that run long; the open
  question on check timeouts stays open.

### Driver run on lower models (0.13.0)

One run, 2026-11-24: `run-phase.py` on the same task, `p2-multistep`,
written as a one-phase, one-stage plan in the new layout in a git copy of
the eval repository, with only Opus and Haiku offered and the eval's
project rules (git state and `plan/` closed to builders).

- **Result:** the driver exited 0 on its first run with no halt; the
  task's files, copied onto a fresh eval repository, pass the hidden check
  (`RESULT pass`). Cost $0.70: revise on Opus high $0.38 (285k tokens,
  `Result: unchanged`), the stage on Haiku high $0.01 as claude reported
  (188k tokens, accepted on the first try), the review on Opus high $0.31
  (300k tokens, no findings).
- **What it showed:** the session ran one command and wrote nothing. The
  driver routed, built from the stage packet, gated, committed with the
  usual trailers (`Stage`, `Plan`, `Tier`, `Model`, `Effort`, `Attempt`,
  `Tokens`, `Cost`) and finished the phase (`Phase:` commit); the
  stage-stats table came out of the report. Unlike the 0.11.0 run, nothing
  was built or capped by the orchestrator.
- **Not exercised:** a failing build, the ladder, the reviser after a
  failure, a halt and rerun, review findings and fix builds, premium
  routing. The tests cover these with a fake claude; the real-routing run
  is still to come.

### Driver run with the real routing (0.13.0)

One run, 2026-11-24, on real work rather than an eval task: none of the
eval tasks scores above `small`. The work was a one-stage plan to rewrite
the parts of `model-selection.md` that still described the session-run
loop, built in a clone of the branch, with the plan's model list but Fable
offered at low and medium only (the user's quota limit; with Fable at low
alone, `middle+` and `top` route to Opus high, which scores within the tie
margin and costs less, so no premium pair would run).

- **Result:** built after two halts, each answered as SKILL.md says, with
  exit 0 on the third run. The guide change, with a new guide test, was
  taken onto the branch. Cost $3.60, of which $2.55 premium (all Fable
  low; Fable medium never routed).
- **Run 1 (exit 10, `plan-gap`):** the pre-phase reviser on Fable low
  ($0.77) raised the brief to revision 2, adding three citations it found
  in the guide. The stage built on Opus high and passed first time ($0.42).
  The review on Fable low ($0.94) found a bug, which the driver fixed with
  a fix build on its own ($0.19, a `Fixes-Stage` commit), and two findings
  for the session: two more sentences still had the session routing, and a
  `models-stale` halt with no profiles gave advice that only halts again.
- **Answer and run 2 (exit 10, `plan-gap`):** the session revised the brief
  to revision 3, re-citing the guide as built (a reopened stage's
  citations describe the code its earlier build changed). The driver
  rebuilt the reopened stage as a fix build ($0.44), archived the old
  review and reviewed again ($0.84): ready, with one finding, that
  revision 3 had no line in the phase's Notes.
- **Answer and run 3 (exit 0):** the session added the note; the driver
  marked the finding answered and finished the phase.
- **What it showed:** premium routing and spend, the reviser before a
  phase, review findings turned into fix builds, two halts and reruns, and
  a reopened stage rebuilt on a new revision all ran on real models.
  Every halt's `next` was enough to answer it.
- **Not exercised:** a failing build and the ladder, a budget stop, and the
  revise cap.

## Load routing replaced tiers (2026-12-03)

The driver routed each stage by a tier read off seven scores in the brief,
and each review or pass by a stand-in score string that encoded its role as
a fake stage. Neither was measured: a planner's score could not be checked
against the code, and the tiers mapped to model profiles that went stale
when the offered models changed. The model-selector plan replaced both:

- **Briefs carry `load` facts.** Reasoning items, span, context lines,
  thinking items and change lines are counted from the brief and the
  repository, so a reviewer can check them; `pd.rules.load` turns them into needs
  per dimension, and an old-form brief is converted when read.
- **Calls route by role.** `build` (builds and fixes, by the stage's
  needs), `pass` (the structure pass and the audit), `review`
  (prepare, revise and phase reviews) and `top` (the premium reviser and
  the review of a phase whose stage meets route_call.is_top).
- **A local fix routes as a build** with the finding's change lines, not
  on a fixed cheapest model first.
- **Each build and fix records what it was routed with**, so the commit
  trailer and the assessment read the needs routing used instead of
  recomputing them from a brief that may have changed since.

## Tier routing replaced benchmark routing (2026-12-04)

- **Calls route by tier.** models.json rates each model and thinking
  level on four needs and sorts the standard rows into tiers, so a call
  takes the lowest tier that meets its needs and a failure steps up one
  tier. Benchmark levels, observed levels and failure-rate cost estimates
  gave picks nobody could check by reading the table; a change to
  models.json makes every plan's models.md stale.
- **Prepare runs one tier below the build pick; a stage revise runs on the
  lowest standard tier rated comprehension 2 and context 2.** Prepare edits
  briefs before any build, so the tier below the phase's highest need is
  enough; a revise rewrites a brief from a failure, which needs comprehension
  and context whatever built the stage, so it no longer reads the last
  builder.

## 2026-12-21: the 1-hour cache for planning calls

Planning moved to the 1-hour cache (`CLAUDE_CODE_PROMPT_CACHE_TTL=1h`) for the
plan, outline, architecture and outline-review agents; an exported value still
wins.

- Measured on 11 plans: 40 re-entries cost $35.68 of the $145.22 of planning.
  Each re-read 20 to 30 files in a new session less than an hour after the
  layer's last step.
- Layer re-entries now resume the layer session within 50 minutes. A resumed
  session reads its prefix from the cache, so the 1h write (2x the input rate
  against 1.25x) pays back where the 5m cache had expired.
- Builders stay on 5m: their turns come seconds apart, so the cheaper write
  is never outlived.
