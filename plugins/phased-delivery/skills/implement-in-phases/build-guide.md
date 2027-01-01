# What the driver does: reference

`scripts/run-phase.py` builds one phase. This file describes what it does
at each step, so a halt can be understood; it gives the session nothing to
do. What the session does is in [SKILL.md](SKILL.md): run the driver,
answer its halts, and build a `session_only` stage. The routing rules are
in "Route each stage" below.

```
run-phase.py PHASE_DIR [--repo DIR] [--table PATH] [--work DIR] [--allow-fable]
```

`--table` names the model table `route` reads in place of the plugin's
`models.json`. `--allow-fable` lifts the premium week's checks for
this run ("Limits" below).

The project's instructions, commit subject suffix, trailers and suite come
from the plan's `build.json`: `{"instructions": [repo-relative paths],
"subject_suffix": str, "trailers": [str], "suite": str}`, every key
required. `suite` is the command that runs the project's whole test suite
from the repository root, or `""` for none. `build.json` may also hold
`stage_pairs`, `{"NN.n": "<model> <effort>"}`: a row of `models.md` per
stage, where that stage's builds and fixes start the ladder instead of the
needs' pick (a premium pin applies only while the premium cap has room, else
the ladder starts at the top standard row); a `stage_pairs` that is not an object of strings is a
`build.json` error. `build.json` may also hold `test_limit`, an integer of 0 or above:
the most new test cases a phase may have, one allowance that its `tests` stages
and its test step share (default 2, and 2 for any higher value; 0 allows none); and `test_command`,
a string: a command run through `sh -c` from the repository root, with the new
tests' `file::name` ids appended, each shell-quoted (such as
`cd app && python -m pytest -q -p no:cacheprovider`); unset, no new test is run; and `test_review`, a boolean (default true): false
skips the test step's review call. A missing or invalid
`build.json` exits 2 naming the file and the key, before any step.

Exit 0: built. Exit 10: halted, with `{step, stage, reason, detail, next}`
in `record.halt` of the phase's `phase.json`. Exit 2: bad usage. Each run
prints a report: every stage and its status, the review findings and their
outcome, a `Fix test files:` section listing the test files outside their
briefs that fixes changed (`tests_outside`), an `Outcome tests:` line and
`Outcomes without a test:` list from the test writer's report (each outcome it
skipped, with its reason; tell the user each one), the curator's lists
("Curator step" below), the halt, a `Prepare:` line
(`run`, `skipped (nothing unresolved)` or `not run (halted)`), which tools built
(`Builds:` line), how many recorded calls each tool ran (`Calls:` line), a
`Time:` line,
a `Reads:` line and, for a built phase, `stage-stats.sh`'s table. The
`Time:` line sums the phase's records by step: builds, fixes, checks,
prepare, revise, stage-review and review, each in minutes and seconds, leaving out steps
with no record and adding `(N unknown)` for entries recorded without times,
and ends with the model's own time (`model Xm Ys at N output tokens/s`,
from the calls' API time and output tokens) when any call recorded them.
The `Reads:` line sums the builds, fixes and runs: `Reads: N lines beyond
the pack, M test runs in K calls`, adding `(U unknown)` for entries recorded
without measures, or `Reads: none` when there are no entries. The work folder keeps each call's prompt,
output and `report.md` in a numbered folder: it is
`<plan dir>/runs/<phase dir>/<UTC start>/`, which git ignores through
`runs/.gitignore`, unless `--work` names another; the first stderr line
names it, and its `feed.log` keeps all of stderr. While a
call runs, the driver prints its feed to stderr, each line tagged with the
call, its stage or else the phase, its model and its effort letter (`l`,
`m`, `h`), such as `[build-01.2-sonnet-h]` or `[review-01-opus-m]`: its
thinking summaries, messages, tool calls, failed tool results and result.
A line no model wrote names a script instead. The driver prints a
`[driver-script]` line for each step it takes (stage build, checks, result,
commit, reject, prepare, revise, review, fixes, finish, halt), the suite's
lines as `[suite-script]`, and passes through `[check-01.2-script]` lines for
each check's command, output and exit code, which it gets from
`build-check.py record --live`, and `[measure-01.2-script]` lines for the
measurer's findings.

## The parts

- The driver reads each stage's brief from its stage file
  (`<phase dir>/NN.n.json`) and resumes from the records alone: a rerun
  clears the halt and continues with the first step not yet recorded. A
  phase with `built` in its record and every stage done is only reported.
  When such a phase has a stage not done (reopened, or added since),
  the gate's start removes `built` and the run builds the stage,
  reviews the phase again, runs the suite and sets `built` again.
- Every model call is a headless `claude` or `codex exec` that the driver
  itself starts (see "Model calls"), at the model, thinking level and cost
  cap `select-models.py route` prints. Every call goes to the tool the
  choice gives, among the tools that are not out: the tool of a pinned row,
  then of `build_tool`; else the tool the exchange already uses; else the one
  with the lower usage figure, then the less used fullest window, then the
  cheaper offered row, then, in a complete tie, the one drawn from the
  exchange's key. A pin or `build_tool` (`claude-code` or `codex`, an
  optional key of build.json, for builds and fixes) is a preference: while
  its tool is out, the other one takes the call. `AI_CLAUDE=off` and
  `AI_CODEX=off` put a tool out. A call a tool refuses is undone, recorded as
  `moved`, counted as no try and run again on the other tool. A tool refused
  for usage stays out until its return: a future reset, else 15 minutes. With
  both tools out the driver waits for the first to return, and halts `no-tool`
  when neither has a return time. See [codex.md](../plan-in-phases/codex.md).
- `scripts/build-check.py` keeps the attempts, gates each build, records
  the needs each attempt was routed with and makes the commits, so nothing is counted or written by
  hand.
- Before every try of a model call the driver takes a baseline: private
  copies, under the git directory, of the index, the tracked and untracked
  files git does not ignore, and the plan folder without `runs/` and the
  work folder. A refused or stalled try is put back to it exactly, your
  uncommitted work and the index included, before the try is recorded.
  Python and pytest cache files are never compared or restored.
- After a completed call the driver puts back what its role may not leave
  changed, names those paths in the feed, and then:

  | Call | May leave changed | When it changed anything else |
  | --- | --- | --- |
  | builder, stage repair, fixer, test writer | the repository, but no `preexisting` path and nothing in the plan | the attempt, or the writer's call, is rejected |
  | test reviewer | nothing | its verdicts are discarded and every test is kept |
  | stage review | test files in its `Test folder` | its report stands, unless it changed a `preexisting` path or a plan file: then it is asked for once more, and a second such call halts `review-invalid` |
  | phase review | nothing | its report stands, unless it changed a `preexisting` path or a plan file: then the review runs once more, and a second such call halts `review-invalid` |
  | prepare, revise | the plan, but no `record`, except that a split deletes its stage file | halts `build-error` naming the paths |
  | curator | the repository, but no `preexisting` path and nothing in the plan | halts `curate-failed` |
  | curator check | nothing | its verdicts stand |

  A change of only a stage record's `items[].answer` is put back without a
  rejection by a builder, fixer or test writer and without a halt by any call;
  any other record change halts `record-changed`.
- You may edit files while the driver waits between two calls. Before the
  next call it compares the repository with the state its last step left and
  adds each path you changed to `preexisting`, so no gate counts it and no
  restore touches it. A path that is a file of a stage not yet built, or that
  an earlier call left changed and uncommitted, could be yours or the call's:
  the driver then makes no call and halts. Do not edit while a call, a check
  or the suite runs: the driver cannot tell such an edit from theirs.
- A file git ignores by itself, such as `.env`, is watched by its size and
  modification time, and a call that changed or deleted one halts. A folder
  ignored whole, such as a cache, is not watched.
- Those halts, a baseline that cannot be taken, compared or put back, and a
  call that moved `HEAD` are final `build-error` halts: the run ends in any
  step, and the driver restores, commits and records nothing
  after it but the halt. After a failed restore the detail names the folder
  `pd-base-*` under the git directory that keeps the copies.

`CLAUDE_BUILD_PERMISSIONS` unset gives each call `acceptEdits`: file edits,
and commands the project's allow rules permit. A session already in a
sandbox container may set it to `bypassPermissions` (the ai-coding sandbox
sets it already).

## Suite runs

With `build.json`'s `suite` not `""`, the driver runs it at these times, each with its `when`:

- `start`: before a phase's first build, when no stage of the phase has an attempt. A failure is only recorded and the
  stage is built;
- `review` and `fixes`: before the phase review and after its fixes ("Review and fix");
- `edits`, on uncommitted work:
  - before a review fix that passed its gate is committed; a failure rejects the try;
  - once `record.review_restarts` is set, before each stage commit; a failure rejects the attempt and the stage's
    ladder goes on. Putting a committed version back after a failed rebuild runs none, as that code was committed
    before;
  - before each commit of the test writer's work; a failure does not stop the commit, so a new test that exposes a
    bug is committed;
  - when the docs curator's edits need a reader check ("Curator step").

For runs that finish within the limit, the driver restores paths first changed by the suite, except during docs curation.

Each run is added to `record.suite` of `phase.json`: `started`, `seconds`, `exit`, `head` (`""` for `edits`), `when`
and, for a run stopped at the limit, `timed_out`. A run still going at 240 seconds is stopped with its process group
and never counts as a pass. A timeout in the docs curator step fails its check (`curate-failed`). Other timeouts trigger
one speed-up attempt.

For a single pytest command whose collection can be read, `suite-speeder` can change fixture decorator scopes in Python
test files and request pytest-xdist worker count and distribution mode options. The driver keeps only verified edits and
options. If the suite still exceeds the limit, the changes cannot be verified, or collection is unsupported, the driver
tries the test curator on a snapshot that includes pending edits and applies removals only in files without user edits.

The driver checks the finished run against the original collection, allowing the curator's removals. Any test that did
not pass must give the same result on the original files when run with `test_command`. When collection is unsupported,
the suite must exit 0 within the limit. The caller receives the accepted run's exit and output. The driver appends
accepted options to `build.json`'s `suite` and commits test changes in files without pending edits. A failed speed-up
rolls back its changes and halts `suite-slow`, leaving the pending edits in the tree. Each attempt is recorded in
`phase.json`'s `record.speed_ups`.

## Start and prepare

In a repository whose git tracks the phased-delivery plugin itself, the
driver first re-executes that plugin as of the phase's `start_commit`
(`HEAD` until a stage of the phase has an attempt), so the phase's own
edits to the plugin never change the driver building it: it extracts the tracked plugin folder
to `<plan>/runs/<phase dir>/plugin-<short commit>/`, reused when present,
and prints `plugin: repo at <short commit>` after the `work:` line.
Untracked copies of the plugin do not count.

While no stage of the phase has an attempt, the driver first runs
`plan-check.py --relocate NN --base <start_commit>` (`HEAD` before the
first start): in each stage with no attempt and no pinned revision, it
rewrites the `where` of a `code_read` citation whose shows words left the
cited lines but are found now. A failure halts `revise-failed`.

Every run then runs `build-check.py start`, which validates the phase.
The first time, and on every rerun while no stage has an attempt, it
writes `start_commit` as HEAD and the paths already modified
(`preexisting`), so a phase that halted before building anything starts
from the plugin fixes committed since; once a stage has an attempt, a rerun adds the paths modified since, other than
stage files and the plan's, so files the user added or edited between runs
are never restored. A brief changed without a higher revision halts
`brief-changed`; any other refusal halts `revise-failed`.

A light plan (`size.verdict` `light` in `plan.json`) has one stage and no brief
review, stage review or prepare reviser. A `plan-check.py` that fails before the
build halts `revise-failed`, and a build the gate accepts is committed. A failed
build is retried and revised as below, and the suite, test step and phase review
run as for any plan.

On a phase with no prepare run recorded and no stage attempted, the
driver then prepares it:

1. runs `select-models.py check <plan>/models.md`; a stale table halts
   `models-stale`;
2. skips the prepare, printing `prepare: skipped (nothing unresolved)`
   (the report's `Prepare: skipped (nothing unresolved)`), unless
   `plan-check.py --phase N` fails, or the brief review below has a finding
   or leaves an open item for prepare. Plan-check locates citations by
   their `shows` text, so moved code still passes when the text matches;
3. otherwise gives [revise-guide.md](revise-guide.md) to a headless reviser at the
   `prepare` pick (`route --tool <tool> --role prepare`, one ladder step below the build pick for
   the highest of each need across the phase's stages), with "none" or the
   brief review's findings and open items as the problem and the
   context pack of every stage of the phase after its inputs, and records
   the run as `prepare` (records from before the rename say `revise`). A report whose `result` is `escalate`, or none, halts
   `escalated`; a revised plan that fails `plan-check.py` halts
   `revise-failed`.

Prepare also writes the briefs of the outline stages: a stage file that
holds only an outline (plan-in-phases' `run-plan.py` writes no brief) gets
its brief in build order from the driver or a brief call.
On a stage's first try, when `driver_briefs` in `build.json` is not false
and every file of its outline that carries load (any file but a
documentation file or one marked `comments_only`) has `lines` `under 30`,
and the stage is not of kind `tests`, the driver writes the brief itself from the outline, with no call: its
checks, its answers to the stage's items (model `driver`, effort `none`)
and `record.brief_by` `driver`, printing `brief NN.n: written by the
driver`. When it cannot answer an item, or the written brief fails
`plan-check.py`, it puts the outline back, prints `brief NN.n: driver
brief failed plan-check, brief call` and makes the brief call. A brief
call is routed as role `brief` (`route --tool <tool> --role brief`) and its feed line
reads `brief NN.n: role brief, up N, <pair>: <why>`.
Each call is given the stage's outline, the plan and the code as it is now,
and its answer is gated with `plan-check.py`; a failed gate gives its
problems to the next try, up to three tries in a run. A call that answers
with `files_request` uses a try: the driver lists the files in the stage and
its phase, or puts both back when the phase check then fails, and the next
try is a new session given the outline as it then is. A call that answers
with questions writes `questions.json` and halts `brief-questions`; a stage
without a brief that passes after three tries halts `brief-failed`. Each
halt's `next` says to settle the cause with the user in the specification,
the design or the stage's outline and rerun, and the rerun writes the brief
again.

Once every brief is written and `plan-check.py` passes, one `brief-review`
call (role `pass`) reads all the phase's briefs together before the first
build, even for a single stage. It answers each `open` assumption or note with
`at build:`, as `settled`, `later` or `change`. The driver writes each
`settled` answer to `phase.json`. Findings, items answered `change` and
unanswered items go to the prepare reviser as a `brief-review: phase NN`
problem, which also lists the `later` items: they stay open for the phase
review. When the initial `plan-check.py` fails, the reviser runs before
brief writing with "none" and the feed prints `prepare: plan-check failed`. A
recorded review is not repeated: a rerun applies its answers and gives the
reviser only what no prepare run has had. A review call without an accepted
answer halts `build-error`, and the rerun makes it again.

On a rerun before any stage has an attempt the driver runs `plan-check.py`,
writes any brief still missing and takes the review step.

## Build each stage

The stages not done are built one at a time in build order (the `order`
chain, ties by id), not id order; a stage marked parallel is not built in
parallel. For each:

1. A `session_only` stage halts `session-only`: the session builds it
   (SKILL.md, "A session-only stage").
2. **Route.** `route --tool <tool> --role build` with the stage's needs (computed from
   its brief at the phase's `start_commit` and the prompt estimate), its
   change lines and the prompt tokens, moved `--up` one ladder step per three
   failed or rejected attempts, or `--down` one step per budget stop at the
   brief's current revision. A revised brief keeps the count of failed and
   rejected attempts; an accepted build ends it. The premium model is offered only within its weekly room (route
   does this; see "Limits").
3. **`can-try`.** A pair used up at this revision (three failed or rejected
   attempts, or one accepted or stopped), or a stage that has both failed and
   hit its cap at this revision, is not dispatched: the stage is revised
   (below).
4. **Dispatch.** [stage-builder.md](stage-builder.md) unchanged, then the
   project instructions, the stage packet (`plan-check.py --packet`), the
   only plan text a builder is given, holding `Outcomes:` (the outcomes the
   stage names, or every outcome for a docs stage) before the stage's brief
   and ending with `Check times:` (each check command's last recorded
   seconds), and the stage's context pack: the current lines of the code its
   brief cites, found by their
   shows words wherever the line numbers now point, in the cited file,
   then in its tracked sibling files (text, at most 1 MB), else as the lines at the phase's base headed
   `as of <base> (changed by this phase)`, each widened to its enclosing
   Python function or class or Markdown section when that is under 150
   lines, the module-level non-test helper functions of each Python test
   file the stage edits, the citations not found, `Design text:` (each
   spec or design section the brief quotes, whole), `Built earlier in this
   phase:` (the commit of each earlier stage of the phase and the paths it
   changed), the diff of its files
   since the phase's `start_commit`, for a docs stage `Plan changes:` (the
   paths changed since the plan's first phase started) and the handoffs of
   earlier calls (see "Handoffs"). A retry after a failed try also gets
   `- Previous try failed:` lines with each failing check's command and
   the end of its output. A fix of a review finding gets the same packet
   and pack.
   A revise run after a stage failed gets that stage's packet and pack, and
   runs on `route --tool <tool> --role revise`, the cheapest standard row rated comprehension 2
   and context 2, whatever built the stage.
   A reopened stage (committed, then its
   brief's revision raised) is rebuilt the same way as a fix, with its
   earlier commit named.
5. **Gate.** `build-check.py record` with the call's exit, tokens and cost,
   and `--beyond-pack` and `--test-runs`, which the driver counts from the
   call's `stream.jsonl`: lines read by Read, `sed -n` or `cat` outside the
   pack's excerpts, and pytest, unittest, go, npm, cargo and similar test
   runs. The dispatch names the check command (`build-check.py checks`),
   which writes `checks.json` in the call's folder; `record --reuse` takes
   that builder run in place of running the checks again when its stage and
   commands are the brief's, every exit is 0 and its tree fingerprint is the
   tree's now (recorded `checks_reused`), and otherwise runs them:
   - accepted (no changed file outside the brief's `files`, every command
     in its `checks` passed, no high measured finding): `build-check.py
     commit`. `checks` measures the stage's files against the limits of
     `build.json` and the registry (format `practice settings`), drops what
     the brief's `allow` covers and records the findings on the attempt as
     `measured`;
   - a high measured finding routes as practice: after two attempts at the
     revision with a size kind (`limit`, `growth`, `split`, `dense`), or an
     `orphan` defined outside the brief's files, the reviser takes the
     stage; any other kind first climbs the ladder. The reviser gets
     a `practice: stage NN.n` problem with each finding and its base value;
     the next builder gets the last attempt's high findings as `- Previous
     attempt measured:`. On the stage's second practice revision the
     reviser runs on the `top` pick, once per phase, only with
     `premium_reviser` on; the premium model only within its weekly room. A reviser
     answer of `unchanged` or `escalate`, or a third practice revision in
     one run, halts `practice-unresolved`;
   - blocked (exit 6): a check failed that passes at the phase's
     `start_commit` and fails at HEAD, and an earlier commit of the phase
     broke it. The attempt is recorded `blocked`, its `why` naming the
     check, the stage of the first commit after the last phase commit at
     which the check passes, and that commit (`blamed: {stage, commit}`,
     the full SHA). A check failing at `start_commit` too is `failed`, as
     before. A fix try is never blocked, and a try is blocked only when
     every failed check is blamed on another stage (the first check's
     blame is the one named); a failed check with no blame (it fails at
     `start_commit`, or its commit belongs to no stage) or blamed on the
     try's own stage makes it `failed`. A
     blocked attempt is no failed try of the revision and does not
     use up its pair (`can-try` lets the pair try the stage again). The
     driver runs the reviser on the blamed stage's phase, with the check
     and the blamed commit as the problem (a halt `revise-capped` if it
     leaves the plan unchanged), then builds the stage again;
   - failed: the stage is routed again, on the same pick until its third
     failure, and the retry gets the failed try's diff (`failed.patch` in
     its call folder) as its `Failed try's diff` input. After a failed check
     or a measured finding the try's edits stay in the tree. An attempt
     refused before any check runs has all its uncommitted edits restored
     first, those in the stage's own files included; `preexisting` paths,
     plan files and caches are kept. It is refused for paths outside the
     stage and for the test cases its call added. The gate counts the cases
     pytest collects, parametrized rows included, and one per Go test
     function, in the tree as it stood before the call and as the call left
     it; cases under the plan folder do not count. Besides the outside
     paths, the `why`, also in the feed line, is one of:
     - `adds <n> test cases, builder may add 0: <path::name (count), ...>`,
       or `fixer`: only a build, or a reopened stage's rebuild, of a stage of
       kind `tests` may add cases;
     - `adds <n> test cases, an unlisted test may add 0: ...`: such a build
       may add cases only of the tests its brief lists with action `writes`;
     - `adds <n> test cases, <phase folder> may add <limit>: ...`: such a
       build added a case, and the phase's new cases since `start_commit`
       that still exist are more than its limit, `test_limit` or 2, the
       lower;
     - `changes non-test files: <paths>`: a stage of kind `tests` changed
       them;
     - `test cases not counted: <reason>`: the tree the call left cannot be
       collected or, when a `tests` stage adds a listed case, not without the
       `preexisting` paths, which its commit leaves out. When the tree before
       the call or an earlier commit of the phase cannot, nothing is recorded
       and the driver halts `build-error`;
   - budget stop: the first of a stage at its revision runs the reviser,
     which may split an `internals` stage (revise-guide.md); if it leaves
     the brief unchanged the stage is routed again one step down, and if it
     revises it the new revision is built. A later budget stop at the same
     revision is routed again. After every budget stop the edits are
     restored as after a refused attempt, and the next build gets no diff;
   - stalled (exit 7: no progress for
     `CLAUDE_BUILD_STALL` seconds while the model worked or a command ran):
     the call's folder is kept as `NN-label.stalled-K`, its edits are
     undone and it runs once more in a new folder, not as a try of the
     pair; a second stall moves the call to the other tool, as a refusal
     does, and halts `stalled` when that tool is out. Exit 10 (no
     progress for `CLAUDE_BUILD_TASK_STALL` seconds while a background task
     was listed, or the call's third hung command) halts `stalled` at once,
     with the verdict and the `stall.md` path. This exit 10 is
     the call's, kept apart from `run-phase.py`'s own exit 10
     (halted). Each stalled call is recorded with its exit (for a stage, as
     an error attempt), so a premium call's cap is charged to the premium week; a stalled
     prepare, exit 7 or 10, does not count as the phase's prepare. This
     holds for every model call, not only builds;
   - error (a build exit other than 0, 7, 8 and 10; not a try of the
     pair): halt `build-error`. The driver halts so before the build call too, when
     the gate's shell cannot start a check's first program;
   - the builder's report has `result` `stopped`: the attempt is rejected
     and the stage revised, with `reason.why` as the problem. A builder that edited the plan or a
     `preexisting` path is rejected and the stage routed again.
6. **Stage review.** Every build or rebuild the gate accepts, with a `done`
   report and no plan edit, is reviewed before its commit. The
   `stage-review` call ([stage-reviewer.md](stage-reviewer.md), routed by
   `route --role pass`) gets an ID for each new function that resembles an
   existing one and for each behaviour, contract and `Done when` item of the
   brief, the changed code paths not compared, the uncommitted patch, the
   stage packet and `scratch-NN.n`, its test folder under the run's work folder.
   A report that omits or repeats an ID, adds an unlisted ID or answers one
   `not-checked` is asked for once more with the problems. If that attempt
   still fails validation, the run halts `review-invalid`. A capped attempt resumes once with a
   $0.30 top-up to submit its report. If the top-up moves to the other tool,
   it starts a new session at the routed cap. If the top-up reaches its cap,
   the run halts `review-capped`. The report's findings decide the next step:
   - a `question`: halt `question`;
   - a `plan-gap`, or a `fix` or `remove` that needs a file outside the
     stage: the revision below;
   - any other `fix` or `remove`: one `stage-repair` call
     ([stage-builder.md](stage-builder.md)) with those findings, at the
     build's pick, forking its session when available. The gate checks the
     repair within the stage's files and records it with `origin`
     `stage-repair`. It answers each finding `fixed`,
     `disputed` or `needs-files`. A repair that passes with no `needs-files`
     is committed; one that fails, stops, leaves a finding unanswered or
     needs files goes to the revision. A repair call that ends in a service or
     sign-in failure halts `build-error`;
   - otherwise: commit.

   **Revision.** The stage gets one. The accepted attempt is rejected, the
   build's code is put back to `HEAD`, and the reviser is given the open
   findings as a `stage-review: stage NN.n` problem, with the discarded build's
   diff (`failed.patch` in its call folder), which the rebuild gets too. It may
   change only that stage's `brief`. A `revised` brief that passes `plan-check.py` with nothing
   else changed is built and reviewed again, before any other stage; when the
   brief is now `session_only`, or builds on or is ordered against an
   uncommitted stage, it restores instead. An `escalate` for a choice the
   specification leaves open halts `question`. An unusable revision is
   undone. A failed reviser process halts `build-error`.

   **Restore.** Once the stage has had its revision, the driver does not
   revise it again or halt for its findings: a second revision that the
   review or the rebuild calls for (ladder used up, budget stops, measured
   findings, a blocked check, a stopped builder) goes back instead to the
   last version that passed the gate. The code and the stage's brief of that
   version are restored (the brief at a new, higher revision), the records
   written since are kept, and the gate runs again with no model call,
   recorded as an attempt with `origin` `recheck`. That version is then
   committed; if it fails the gate, the run halts `build-error`. A rebuild
   that ends in a service or sign-in failure halts, and a failed try with
   ladder steps left is tried again, as for any stage.

   A finding the commit leaves open (disputed, or not settled) is kept in the
   stage record's `stage_review_findings`. A halt during the review, the
   repair, the revision or the restore is reported at step `build` and
   rejects the accepted build, so a rerun builds and reviews the stage again.
7. **Commit.** Only the stage's changed files, with the subject `NN.n
   <title>`, or `NN.n fix: <title>` once the stage has a commit, and the trailers `stage-stats.sh` reads (Stage, Plan, Needs
   (the needs the attempt was routed with, recorded by `build-check.py
   record --routed`), Tool, Model, Effort, Fix-Reason (on a fix: the review findings it fixes, the
   restore of a failed rebuild, or the brief's new revision), Attempt, Tokens, Cost, Tool-Calls, Seconds,
   Beyond-Pack, Test-Runs, Output-Tokens and Model-Seconds (`unknown`
   when not recorded), Plan (which
   `stage-stats.sh` uses to match a fix to the stage of its own plan), and an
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

A halt during a build, except a final one (see "The parts"), restores every
uncommitted path but the plan's and the preexisting ones, so a rerun starts with no uncommitted
change left by the halted build. Any build puts
every review file present aside as `<name>-N.json` and clears the
findings, so the phase is reviewed again; the restart (below) puts aside
`review.json`, and `review-tests.json` when a finding of it led to the restart.

## Route each stage

The driver, `scripts/run-phase.py`, is the one that routes: before every
stage build, fix, revision and review it runs

```
python3 scripts/select-models.py route <plan>/models-available.json --tool claude-code|codex --role build|fix|pass|review|phase-review|top|prepare|revise|test-writer|test-reviewer [--needs comprehension:N,context:N,thinking:N] [--down N | --up N] [--premium-cap-usd USD] [--prompt-tokens N] [--change-lines N] [--table PATH]
```

`--needs` is the stage's three needs (see "Needs" in
[model-selection.md](../plan-in-phases/model-selection.md)), computed from
its brief at the phase's `start_commit` with the prompt estimate (the
characters of the call's guide and inputs over 4), which raises the context
need to at least 1 from 35000 tokens. `--premium-cap-usd` is the dollar cap
the premium week's budget leaves (see "Limits"); `--prompt-tokens` and
`--change-lines` size a build's token cap. `--table` defaults to the plugin's
`models.json`. The session routes nothing itself; the driver routes
each call to Claude or Codex by the choice (see
[codex.md](../plan-in-phases/codex.md)) and names that tool in `--tool`. It prints one JSON
line: `model`, `effort`, `name`, `premium`, `step` (null for a premium row), `levels` (the pick's ratings),
`needs` (the needs it was routed with), `cap_tokens`, `cap_usd` and `why`
(the rules that shaped the pick). Exit codes: 0 printed; 2 bad input (fix
it from the message; an offer with no standard row is bad input, since
premium-only sessions are not supported); 3 model table missing. The driver
halts `build-error` on any exit but 0, with route's message; it never falls
back to a pair of its own, which would get around the premium budget and the
cap.

Standard rows of `models.json` carry a model step, dearer and stronger as it
rises: step 0 holds one row, and steps 1 and 2 each a medium row and a high
row. The step 1 rows of Codex are rated for every need, so a role the table
below gives step 2 takes step 1 at the same effort on Codex, and only `top` and
steps up reach its step 2. Premium rows carry none. Each row has three ratings (comprehension, context, thinking) that meet
every need at or below them; the router leaves out a row the tool's
`models-available.json` does not offer. A pick is a model step and an effort,
named `model effort`; a step's high row is its row rated highest in thinking.
The top standard row is the high row of the tool's top model step.

What each role picks:

| Role | Used for | Pick |
| --- | --- | --- |
| `build`, `fix` | stage builds and review fixes | The cheapest standard row whose ratings meet all three needs; when none does, the top standard row. |
| `pass` | the stage, outline and brief reviews and the audit | As `build` with needs comprehension 1, context 1 and thinking 3 (step 1 high). |
| `phase-review` | the phase review | The cheapest standard row that meets the highest of each need across the phase's stages, never below the `pass` needs; when none does, the top standard row. Never a premium row. |
| `review` | the planning reviews of the architecture and the spec | The cheapest standard row rated comprehension 2, context 2 and thinking 5 (step 2 high). |
| `top` | the premium reviser | The highest-rated premium row when `--premium-cap-usd` is above 0, else the tool's top standard row. |
| `prepare` | the phase's prepare | The `build` pick for the highest of each need across the phase's stages, one `--down` step lower, never below step 1 high; `--up` steps from there. |
| `brief` | a stage's brief call | The stage's `build` pick when it is at step 0, else step 1 high (the highest offered row below it, else the lowest offered row, when step 1 high is not offered), whatever its retry's `up`. |
| `test-writer` | the phase's test step | The cheapest standard row rated comprehension 1, context 1 and thinking 2 (step 1 medium); no needs. Its record is `record.tests.writer` of `phase.json`. |
| `test-reviewer` | the test step's review | The cheapest standard row rated comprehension 2, context 2 and thinking 2 (step 2 medium); no needs, read-only tools. Its record is `record.tests.reviewer` of `phase.json`. |
| `suite-speeder` | a suite speed-up | The same pick as `test-writer`. |
| `revise` | a stage's revise after failed builds | The cheapest standard row rated comprehension 2 and context 2, whatever built the stage (step 2 medium on the shipped table). |

Other rules of `route`:

| Rule | Pick |
| --- | --- |
| `--up N`, `--down N` | Move N ladder steps from the `build` pick, effort first: up, a medium pick takes its model step's high row and a high pick, or step 0's row, the next step's high row; down, a high pick takes its step's medium row when offered, else the previous step's high row, a medium pick the previous step's high row, and the lowest row stays; a pick reached by stepping down is not moved to the fast row. Past the top standard row, a second step up (with a premium cap above 0) takes the cheapest premium row meeting the needs, else the highest; else the pick stays at the top standard row. N is 0 or more; not both at once. |
| Fast row | A step-0 pick takes the tool's row flagged `fast` (on the shipped table Claude's step 1 medium; Codex has none) while the week's remaining percent is at least 40% times the share of the week still to run, from the newest usage reading (the status line's `claude-usage.json`, or for the driver a recent call's rate-limit event); it stays at step 0 otherwise, and with no reading. A pick reached by stepping down (`--down` above `--up`) is not moved to the fast row. |
| Thinking | The needs' thinking count is met by a row's thinking rating like the other two, and sets the pick's effort: high at 3 or more, else medium. |

The constants (token caps, `TOKENS_PER_PROMPT`, `MIN_CAP_USD`) are at the top
of `pd/rules/routing.py`.

### Limits

- **Caps:** a `build` call's `cap_tokens` is 15 times the prompt tokens
  times one plus its change lines over 50, held between 150000 and
  1500000, so it grows with the change and the starting context; `pass`
  gets 400000, `phase-review`, `review`, `top`, `prepare` and `revise` 1000000. `cap_usd` is that many tokens
  at the pick's input price, rounded to cents, and never below $0.25
  (`MIN_CAP_USD`); for a premium pick, never above `--premium-cap-usd`.
  `claude` stops the call there (`--max-budget-usd`). There is no time limit per
  attempt; the stall watchdog stays as it is.
- **Budget stop:** the first build of a stage's revision that
  stops at its cap (`--max-budget-usd`; the call's exit 8) runs the reviser, which may
  split an `internals` stage. Unchanged, the stage is retried one ladder step
  down; revised, the new revision is built. Later budget stops of that
  revision step down once more without the reviser (see "Build each stage" above).
- **Weekly premium budget:** the premium model drains the whole week fast, so it runs only
  while the week is on pace: before each call the driver reads `claude -p
  /usage` again when its newest reading is older than 300 seconds (without `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`;
  the status line or the build streams when it gives no reading), and the premium model's
  room is at most the share of the week elapsed plus 5 points, minus the
  week's percent used. The premium model is off once the premium week itself, used anywhere,
  is 50% used. Within that, the plugin's own premium calls may use at most 50%
  of the week, at 1.75 plans a day: a plan's share is 50 / 12.25 percent of the week and a
  phase's that over its plan's phase count. The record is
  `${XDG_CONFIG_HOME:-~/.config}/phased-delivery/fable-week.json`, outside
  any repository, kept by the driver (`pd.services.models`) and started over at the
  weekly reset; plans are told apart by the plan folder's absolute path.
  Each premium call is charged its cost (its `cap_usd` when the cost is
  unknown, as for a stall) times the weekly percent per dollar times the
  premium weight, starting at 0.10 and 1.4; `assess-run.py` relearns both.
  Before each call the driver passes the room left, in dollars, as
  `--premium-cap-usd`, or 0 when it is under one useful premium call ($3.50)
  or the phase, the week or the pace room is spent, and prints `Fable off:
  <reason>`.
  After that the premium model is off for the rest of the week unless the user runs
  `run-phase.py --allow-fable`, which lifts the checks for that run.
- **The phase review** uses `route --tool <tool> --role phase-review` with the
  phase's needs, never a step down. `review_pair` is its pick when that is a
  standard row that meets those needs. Stopped at its cap, it halts
  `review-capped`.
- **Codex runs** charge nothing to the premium week: Codex runs on its own
  quota, which the driver reads from Codex's app server at each choice.
- **Codex builds** have no dollar cap: `codex exec` has no budget option.
  The driver runs each Codex call under its sandbox variable (see
  [codex.md](../plan-in-phases/codex.md)).

### Model calls

Every `claude -p` and `codex exec` runs with `PYTHONDONTWRITEBYTECODE=1`, overriding any inherited value.
The `progress.log` result line is `result: success, $<cost>` for a new call;
for a resumed or forked Claude call it is `result: success, $<own> (session $<total>)`,
or `result: success, session $<total>` when the earlier cost is unknown.
After a try's checks pass, a later rejection is reported in the feed as
`stage <id>: rejected after its checks passed: <why>`.

The driver runs every stage, fix, review and revise call as a headless
`claude -p` in the repository, with the phased-delivery plugin off:

- `--model`, `--effort` and `--max-budget-usd` are route's `model`,
  `effort` and `cap_usd`.
- The call kind's guide, stage-builder.md (or phase-reviewer.md and the other
  guides), followed by the shared-guidance files `AGENTS` in
  `pd/data/agents.py` declares for it (for every build kind, reading.md: read
  the code around a line a search found before citing it), goes in with `--append-system-prompt-file`, where the prompt
  cache keeps it across calls; `--exclude-dynamic-system-prompt-sections` is
  always passed so that prefix stays the same. The call's inputs are sent as
  the prompt.
- The call's folder keeps `system.md` (the guide with its shared-guidance files),
  `prompt.md` (that and the inputs together, for
  reading), `report.json` (the checked structured
  output of a build, fix, prepare or revise call) and `report.md` (the final
  message, or rendered from `report.json`), `stream.jsonl`, `stderr.txt`,
  `live.log` (`tail -f` it to watch the call), `progress.log` (one line per
  event), `commands/NN.log` (each command's output, capped by
  `CLAUDE_BUILD_LOG_CAP`, default 50 MB) and, when the call stalls,
  `stall.md`; every file is kept.
- The driver commits; a call never does.

`CLAUDE_BUILD_PERMISSIONS` sets the permission mode. Unset: `acceptEdits`,
so file edits work and commands follow the project's own allow rules (a
command they do not allow cannot run). `bypassPermissions`: only for a
session already in a sandbox container (the ai-coding sandbox sets it
already).

## When a call stalls

The driver's watchdog watches each call in one of three states and stops
it after too long without progress (`CLAUDE_BUILD_STALL` and
`CLAUDE_BUILD_TASK_STALL` set the limits). The stopped try's folder (kept as
`NN-label.stalled-K`) holds `stall.md`: line 1 says how long there was no
progress, in which state and under which variable; then the timeline
(start, state changes, last progress per kind), the open tasks, the
builder's last output and what to check.

| State | Exit | Means | Check first |
|---|---|---|---|
| The model works | 7 | No output for `CLAUDE_BUILD_STALL` seconds (default 300): the model or the service hung. | That the call's tool, `claude` or `codex`, works (sign-in, service status); `stall.md` names it. |
| A foreground command runs | 7 | No output for `CLAUDE_BUILD_STALL` + 600 seconds while a command ran. | The command's log under `commands/`: what it last printed. |
| A background task is listed | 10 | No progress for `CLAUDE_BUILD_TASK_STALL` seconds (default 1800) while a task was open. | The open task in `stall.md` and its log under `commands/`. |

A hung command (no output for `CLAUDE_BUILD_TASK_STALL` seconds) is
stopped on its own: it exits 124 with a `[build watchdog] stopped` line on
its stderr and the call goes on. The call's third hung command stops the
call with exit 10.

To watch a call as it runs, `tail -f` the call folder's `live.log` (the folder named in "Model calls"); `progress.log` has
one line per event.

## Test step

After the last stage commit and before the phase review, the driver makes one
capped `test-writer` call ([test-writer.md](test-writer.md)) that writes tests
from the phase's outcomes and diff. Its `Test limit` input is the number of
cases, each parametrized row one, that its tests may hold in all: `test_limit`
less the new cases since `start_commit` of the phase's other commits that still
exist. With none left, no writer or reviewer call is made. Tests are
optional: no phase requires one of the step's own. A test a `tests` stage
wrote is required by the plan: the writer counts the outcomes those stages
cover as covered and writes no test for them, the inputs of the writer and the
test reviewer name the `tests` stages' test files as required and list them
among the existing tests, the writer never repeats what they assert, the driver
rejects and undoes a writer call that leaves one of them changed, and the test reviewer never gives `cut` or `remove` to such a test. The writer
writes none when no behaviour
passes its value rules, and the test reviewer may give every new test
`remove`; a phase that ends with no new test is built as any other, and its
report lists each outcome without a test with the reason. Its report is
checked and sent back once to the resumed session, or to a new one told which
tests the tree holds when the call goes to the other tool. That check also
refuses, and a second failure undoes and rejects the call for:

- `adds <n> test cases, a test that existed or that the writer did not define may add 0: <path::name (count), ...>`:
  it gave an existing test more cases, an inherited one it overrides included,
  or added a case that no test function it wrote defines;
- `adds <n> test cases, <phase folder> may add <limit>: ...`: the phase's new
  cases that still exist are more than `test_limit`;
- `test cases not counted: <reason>`: the tree it left cannot be collected. When
  a commit cannot, the driver halts `build-error`.

A call that changes a
non-test file other than `CONVENTIONS.md` is undone and rejected, and the
phase goes on with no new tests. The tests are committed alone. Then, unless
`test_review` is false, one read-only `test-reviewer` call
([test-reviewer.md](test-reviewer.md)) on the `test-reviewer` role's row gives
each new test `keep`, `cut` or `remove`; it reads the phase's diffs from two
files in the run's work folder and has only read tools, and a call that
changes a file is undone and rejected. The driver deletes each `remove` test
itself. Each `linters` entry whose `files` glob matches a test file the writer
created or changed, `.py` and `.go` included, runs on those files; with no
matching entry nothing is linted. The `cut` verdicts and the report lines on
added lines go to the writer's one resumed call, together or either alone,
also when `test_review` is false. A `remove` test that call brings back is deleted
again. Then it gets the same case checks, a removed
test's cases giving their places back, but no send-back: refused, it is undone
and the removals are applied again. The result is committed as test files only,
and the reviewer is not called again: there is one round. `test_command` then
runs once through `sh -c` from the repository root, with each new test's
`file::name` id appended and shell-quoted, so shell syntax in it works; unset,
no new test runs. Each failing test becomes a `test` / `fix` finding, and each
line a linter still reports a `structure` finding of kind `lint`, in
`review-tests.json`, the `tests` pass, which the driver writes
without a model call and the fix ladder takes. The writer is null
and no call is made when no outcome names the phase or no place is left. The steps done are kept in
`record.tests.done` of `phase.json`.
`record.tests.writer` sums tokens, cost and seconds over every writer call,
including the resumed call for cuts or lint, and records their count in `calls`.

## Review and fix

With every stage committed and no `review.json`, the driver first runs
`build.json`'s `suite` from the repository root (when it is not `""`),
unless the last recorded run passed on the same commit, which it reuses
(`suite: reused`); the reviewer is given its result, with the end of its output
when it fails. After the fixes, the suite runs again when a fix was
committed since its last run or that run failed; still failing, it halts
`suite-failed` with its exit and the end of its output.

Then the driver makes one review call, `review`, on the `phase-review` pick,
with [phase-reviewer.md](phase-reviewer.md) and the phase's diff from
`start_commit` (every stage and fix commit, `git diff --function-context`, so
each change shows its whole function, or the ordinary diff when whole functions exceed the pack cap). Its inputs also hold the preexisting
edits, the stages that have no check commands, the stages with no stage review
(a light plan's stage), the suite's result, the tests
the phase changed or removed, its new code files, the measured findings of the
phase's files and the files not measured, the carried findings (each stage's
`stage_review_findings`, with what was tried), the phase's decisions, its
`phase.md`, the whole context pack of its stages and the earlier calls'
handoffs. The reviewer covers the phase's outcome, mismatches between stages,
structure and reuse, answers for each new code file, and gives each carried
finding one ruling in `stage_answers`:

| Ruling | What the driver does |
| --- | --- |
| `resolved`, `dismissed` | Nothing more. |
| `fix` | Fixes the finding the ruling links. A failed fix, a plan gap, a fix that would remove a planned contract and a revision that does not stand mark it `unresolved`. |
| `unresolved` | Marks it `unresolved`; with no linked finding, it adds the stage's own to `review.json`. |
| `question` | Halts `question` once the fixes are done. |

An `unresolved` finding is not fixed, asked or halted on: the final report
lists it with that status. A cause outside the review, such as a service
failure, halts as for any fix. When the rebuild for a carried finding fails,
the stage goes back to its committed version before the phase is reviewed
again.

The driver writes `review.json` from the report, leaving out a finding's null
`size`, `kind` or `level`; the file must match `review.schema.json`. A report
that breaks a practice finding rule, or lacks a valid answer for a new code
file or a ruling for a carried finding, is called once more, with the problems
in its inputs under `- The last report's problems:`. An invalid second one
halts `review-invalid`. Rejected replies stay in their call folders, so a
rerun calls the reviewer again. A review stopped at its cap halts `review-capped`.

To a valid review the driver adds, after the reviewer's findings, the measured
ones (`by: driver`), ruled by the reviewer guide's decision table. There is no
second round. The review stands through its fixes, and a rerun after a halt
reuses it, one without findings by its hash in `record.accepted_review` of
`phase.json`.

Each finding's status is kept in `record.findings` of `phase.json`, keyed
by pass, round and index. New findings use round 1. A finding carries
`fix_paths` for edited paths and `removes` for deleted names. The driver's own
findings give their `file` and, for an `unreferenced` remove, its name.
For a `phase` finding in `review.json` with action `fix` or `remove`, the
driver uses the owner of the first `fix_paths` entry with an owner, or the
last stage in build order. A path's owner is the last stage in build order
that lists it. Carried findings keep their stage at this step.
Before any fixer call, each `remove` and `fix` finding on a stage of the
phase is routed by them: one whose `removes` names a planned contract (a
name in plan.json's phase `provides` or `existing`, or a stage file's
`provides` or `uses`) is marked `asked` and halts `plan-gap` at step `fix`,
before every other fix; one whose `fix_paths` its own stage owns stays a
fix there; one whose `fix_paths` all lie in one other stage's scope is
moved to that stage at once; any other with outside paths, split between
its own stage and another too, goes to the
reviser as a failed fix does. One with empty `fix_paths` reaches its fixer.

- `remove` and `fix` on a stage of the phase: one fix build per stage, in
  the order of its first finding, except that after any plan gap every step
  with a `tests` pass finding goes before every step with none (so a bug a new
  test exposes is repaired before the suite judges other fixes), with all its findings as the assignment
  (stage-builder.md, "Fixing review findings"), recorded with `--fix` and
  committed with `Fixes-Stage:`; all of them are then marked `fixed`. A fix
  is recorded with `--fix` and one `--fix-test PATH` per test path its
  findings name in `file` or `fix_paths`: it may change those test files
  outside its brief, which are not counted as outside but saved as the
  attempt's `tests_outside`, committed with it and listed in the report's
  `Fix test files:` section. A fix may add no test case. A first build and a reopened stage's rebuild
  are recorded with no test paths: any outside test file they change fails
  with `changed files outside the stage`. A fix that removes a Python
  `test_*` function or `Test*` class's `test_*` method, or a Go
  `func Test*`, from a named outside test file is still accepted; the
  driver then adds a `by: driver` finding, type `test`, level `medium`,
  action `note`, marked `noted`, naming the fix's stage, the file and the
  removed test, to the review file of the fix's first finding. It is never
  a measured finding, is listed in the report's `Review findings:`, and
  is carried into the new review file when the review restarts.
  Each fix routes as a build with `--role build` and the stage's needs, its
  change lines from its findings (15 per `local` finding, plus the stage's
  change lines when any is not `local`). A fix gets three tries on that pick,
  each told why the last one failed, then three one ladder step up (`--up 1`);
  on the top standard row the first three count as all six.
  A size kind, in its findings or measured high, ends this at the second
  failure: it goes to the reviser. A fix that fails all
  six tries with any other practice finding or high measured finding climbs the
  stage's ladder, three tries a step, then goes to the reviser.
  When the reviser revises, the review restarts: once per phase, the review
  is set aside, the stage is rebuilt and the whole phase is reviewed again.
  After that restart a fix that still needs a revision is noted, or marked
  `unresolved` when carried. A committed fix keeps the review, including
  when it adds a file. A fixer's `result` `stopped` on any try
  ends the fix, with no call one step up: a stop whose `reason.decision` names
  a decision of `plan.json` listing the phase or `all` sends the findings to
  the reviser, whatever its paths; otherwise a stop with `reason.paths` routes
  each finding by what it needs: its `file`, its `fix_paths` and each path
  of `reason.paths` that no other finding of the fix has in `file` or
  `fix_paths`, leaving out the test files the finding itself names. A stage
  covers a finding when its files hold all of that. The finding stays on its
  stage when that stage covers it, else it moves to the first other stage
  that does, unless it was moved before. Each such stage gets one fix of its
  own findings, in the order of each stage's first finding. When all the
  findings of the stopped fix would stay, they count as covered by no stage.
  The findings no stage covers come after those fixes, to the reviser. Once
  a revision restarts the review, the remaining fixes are not run. Any other
  stop sends the findings to the reviser.
  The reviser's Problem holds the fixer's why and `decision named: D<n>`
  or `none`. When the reviser answers `unchanged` with
  `decision_confirmed` true on a named decision, the findings are noted
  with `waived` {decision, why} in their review file, and the review
  neither restarts nor uses up its restart. A fix that
  fails with no such finding, edits the plan or a `preexisting` path or changes none of the
  stage's files halts `fix-failed`, naming the stage and its findings.
- `note`: marked `noted`, listed in the reports, and the phase goes on;
  nothing is changed.
- `mismeasured`: kept, never asked. A `mismeasured` or `plan-gap` entry
  drops the measured finding with the same file, line and kind.
- a `structure`, `leftover` or `reuse` finding of `review.json` that no fix
  took is noted, unless it is carried from a stage; every other open finding is
  marked `asked` and halts `plan-gap` (when one of them is a plan gap) or
  `question`; on the rerun they count as answered.
  A stage the session reopened to answer one is rebuilt first, and the
  phase reviewed again.

A practice revision the reviser cannot make, during a build or a restart,
halts `practice-unresolved`, naming the stage and its findings: the session
revises the whole plan once by [revise-guide.md](revise-guide.md) and
reruns; a second such halt on the stage stops for the user. A review fix
whose fixer named a decision of its phase, confirmed by a reviser that
changed nothing, does not halt so: its findings are noted.

## Curator step

A phase of kind `docs` whose folder holds no stage file is the curator's. After
the start the driver makes one `curator` call
([curator.md](../curate-repository/curator.md)) and then finishes the phase:
no plan check, prepare, brief, tests, review or fix. It checks the edits
against `HEAD`:

- a deleted file or a changed `CONVENTIONS.md` is refused;
- `.py` and `.go` files are compared with comments and docstrings left out;
  changed code is refused, and so is a changed comment a tool acts on;
- for any other file, documents included, `build.json`'s `suite` runs on the edits, when it is not
  `""`, and then one read-only `curator-check` call
  ([curator-check.md](../curate-repository/curator-check.md)) must find each
  such file `text-only`. In a document an agent follows, an instruction that
  was dropped or changed while it still holds is not `text-only`.

Edits that pass are committed alone, with `Phase:`, `Model:` and `Effort:`
trailers and `build.json`'s; with no edit there is no commit. The step is then
kept in `record.curator` of `phase.json`, and no rerun calls the curator again.
The report lists the edited files, each with the check used for it, or
`no text needed an edit`, then the changes the curator leaves for approval and
its suggestions for clearer code.

A refused edit, or a call that fails or stops, undoes every edit of the step and
halts `curate-failed`, naming the paths or the cause; the run does not retry. A
halt of the call itself, such as `stalled`, keeps its reason, and the edits are
undone too unless it is final.

## Handoffs

A builder's or reviser's
([stage-builder.md](stage-builder.md), [revise-guide.md](revise-guide.md))
`handoff` field, at most 50 lines for later sessions, goes to the later calls
of its phase. The phase reviewer's
([phase-reviewer.md](phase-reviewer.md)), at most 50 lines too, is the phase's pruned summary, which
dependent phases get. A call without a checked report, or with an empty
`handoff`, keeps none.

The driver writes it as `handoff.json` in the call's folder, under the phase's
work folder: every line, with the call's folder, label, phase, stage, model,
effort and commit, and whether the try failed (was not committed). Sessions
never write it. Later calls' `inputs.json` gather these items.

The caps apply when the inputs are rendered: each handoff shows headed
`Handoff from <call>:` (with `(failed try)` for a failed try), cut to 50
lines, noting `(N more lines cut)`. A call's context pack ends with the
handoffs it is given: each dependency's from its last review on (all of them
when it has no review), in call order, then the phase's own. Past 300 lines in
all for a review or prepare call, and past 150 lines for a stage call's own
phase's handoffs, the earliest are dropped first, so dependencies' go before
the phase's own, and the inputs say how many were dropped.

## Finish

`build-check.py finish` checks `review.json`, that it rules on every carried
finding, and that every stage has a commit and none is reopened, records the built commit, re-renders
`phase.md` and `plan.md` and commits the plan directory with a `Phase:`
trailer and `build.json`'s trailers; a plan directory git ignores (a plan
kept out of the repository) is left uncommitted. Its refusal halts
`build-error`.

## Premium spend

`build-check.py spend <phase dir>` prints the phase's premium spend: the
cost of every attempt recorded with `--premium`, its cap when the cost is
unknown. The driver passes `--premium` for every run of a pair route marks
premium. It is a report only and routes nothing: the driver no longer reads
it; the premium model is held back by the weekly budget in `fable-week.json` (see
"Limits").

## Session-only stages

A `session_only` stage, built by the session, is recorded with `--model
orchestrator --effort default --tokens unknown --cost unknown`; `record`
exits 2 for that model on any other stage. When it changed no file in the
repository, `commit` makes an empty commit with its trailers.
