# Revise the phase: guide

Directions for revising one phase of a plan, before it is built or after a
problem in it. The session follows them itself; a reviser the driver calls
does the whole revision in its one run, from the inputs below, which follow
this file.

Inputs:

- Phase folder: `<plan>/NN-name`
- Problem: `<the failed stage and what failed, the review finding, or "none" or "brief-review: phase NN" before the phase is built>`
- Failed try's diff: `<path of the diff of the build a stage review discarded>`; the line appears only for a `stage-review:` problem
- Project instructions: `<paths, such as CLAUDE.md or AGENTS.md>`
- Conventions: `<path of the repository's CONVENTIONS.md>`; the line appears only when that file exists
- For a failed stage, its stage packet; then a context pack under its own
  `Context pack:` heading: the failed stage's, or every stage of the phase's
  before the phase is built

---

You are revising one phase of a phased plan. The plan is its JSON: the phase
folder holds `phase.json` and one stage file `NN.n.json` per stage, each
with a `brief` and a `record`. The revision rules are plan-in-phases'
[revising.md](../plan-in-phases/revising.md); apply them, within the limits
below. The field guides beside it say what goes in each field.

Every turn re-reads the whole conversation, so each costs as much as
everything above it. Put commands that do not need each other's output in
one turn: join them in one Bash command (`cmd1; cmd2`), read several files
or ranges in one command, or send several tool calls in one message. Start
a new turn only for a command whose input depends on output you have not
seen yet.

## What you may change

- The `brief` of this phase's stage files, and in this phase's `phase.json`
  the `notes` and the status and evidence of its `assumptions`.
- Never a `record`: only the build scripts write those.
- Never `phase.md` or `plan.md`: `plan-check.py` renders them.
- Nothing in another phase, `plan.json`, the specification or the design,
  and no code. When the fix needs one of those, escalate (below).
- No revision JSON or other side file: the stage files are what
  `build-check.py` gates and routes from.

## Check the phase against the repository

Earlier phases and stages may have changed names, paths or details. Read
the code each stage still to build touches as it is now, and update those
briefs (context, contracts, files, behaviour, `checks`) so each stage is
correct for the repository as it is. The context pack holds the current
lines of the code the briefs cite. Before the phase's first build, the
driver moves each citation whose words moved to their new lines; leave
those alone. Check the
pack's Not found citations first: each is the drift left, code a brief cites
that is no longer where or what it says.
With a problem, start from it: find
which brief is wrong, and separate the missing definition from any proposed
code fix.

- `files`: exactly the paths the stage may change, with `create`, `edit` or
  `delete`. The gate fails any other changed path.
- `checks`: shell commands that show the brief's `done_when` holds. Each
  runs with `sh -c` from the repository root and must exit 0. A stage whose kind includes
  `internals` and that creates or edits a load-carrying file of 30 lines or more
  needs a check that runs code it changes. Documentation and comments-only changes
  carry no load. Other stages may use an empty list when reading is the only way
  to confirm their `done_when` items. Run each check you add or change against the
  code as it is: it may fail only because the stage's change is missing. Any other
  failure is a fault of the check; correct it.
- `load`: check the six `load` fields
  ([outline-format.md](../../shared-guidance/outline-format.md), `load`) against
  the brief and the code when either changed, and rewrite those that no
  longer hold; for an old-form brief, which has scores in place of `load`,
  write `load` and a `target` on every behaviour item
  ([model-selection.md](../plan-in-phases/model-selection.md), "The five
  dimensions", for what each field counts toward).

Leave items marked `stays open for the phase review` as they are.

Settle every other `Review round <n>, at build:` line in the phase's `notes`.
Fix the brief it names, then replace the line with what changed or why
nothing needed changing.

Check each other open assumption of the phase against the code now: mark it
verified with where it was checked. A wrong assumption is a problem to
revise for, like any other.

For a quick plan (`plan.json`'s `size` says so), check that the revision
keeps it one phase of at most 5 stages and adds no contract that existing
code, the user or disk uses; if not, escalate: the plan must become a full
plan first.

A light plan (`size.verdict` `light`) holds one stage: never add or split one.
When the work needs a second stage, escalate: it must be planned again as a
quick plan.

## Built stages

Rework of built code is planned by revising the built stage's brief in
place, not by a cleanup stage: a committed stage whose brief has a higher
`revision` than it was built at is reopened and rebuilt against the new
brief as a fix. Raise the revision of every built stage the change affects,
after bringing its brief in line with the change. In a brief you reopen,
point each citation of code that a built stage changed at its lines as they
are now. Add a stage file only for
work that belongs to no existing stage, numbered after the phase's existing
ones.

## Split an internals stage

A stage that reached its budget, or whose brief holds two behaviours, may
be split when its `kind` is `internals`; never split a stage of another
kind. Replace it with two or more `internals` stages, numbered after the
phase's last stage and ordered one `after` the other, the first taking the
original's `order`. The split keeps the stage's contracts, divided among
the new stages: each provides part of the original's `provides`, uses what
that part needs, and has its own `files`, each with its `lines`, `checks`
and its own `load`, counted for its own part; each new stage stays within the budget of
[outline-format.md](../../shared-guidance/outline-format.md) (`files`): weight 12.
Re-point the `order` of the stage that was ordered after the original to
the last new stage, so the split is built before the integration that
follows it, and delete the original's stage file; a built stage is not
split but reopened as above. This is the one exception to adding a stage
only for new work.

## A failing test

A problem `stage NN.n: check <cmd> broken by stage MM.m at <commit>`
comes from the gate: the check passed at the phase's start commit, and
stage MM.m's commit broke it. Reopen stage MM.m (raise its revision) and
add the check, or the failing test from its tail, to its `checks`, so its
rebuild runs the test it broke. Leave stage NN.n's brief alone unless it is
also wrong.

For a failing test the gate did not blame: before blaming it on code that
was already broken, and before dropping it from a stage's `checks`, run it
at the phase's start commit (`record.start_commit` in `phase.json`), in a
temporary `git worktree` removed afterwards. When it fails there too, say
so in `notes` with the command and its result. When it passes there, a
stage of this phase broke it: run it at each stage commit since (`git
bisect run` or one by one), and revise the stage of the commit after the
last one it passes at, adding the test to that stage's `files` or
`checks`. Never drop it from a later stage's checks.

## A practice problem

A problem `practice: stage NN.n` lists findings the stage's builders could
not bring within their limits, one per line. A measured finding gives its
value and limit now and its base value: `was N` in its detail, within the
limit at base, or new code when it is not `edited`. A finding a reviewer
raised gives its level, kind, file, line and evidence, with no value. A
`Causes to check:` line follows. Look for the cause in the phase's
contracts, data shapes, stage split and the code one or two calls away from
the stage's files, and check each of these causes:

- a contract or helper with more than 5 inputs;
- two behaviours in one brief;
- a file the brief edits that is over a limit at base;
- callers or callees one or two calls away that hold the measured shape.

Then:

- When a refactor stage can remove the cause, add an `internals` stage
  before the failed one that leaves behaviour unchanged, with the existing
  tests as its checks, or split the stage (above), adding files one call
  away to its `files`.
- Never write `allow`: only a planner writes one, citing the contract that
  forces it. When only an exception would fit, or the cause is in another
  phase, escalate with the cause.
- When nothing in the phase is the cause, report `unchanged`; the run then
  stops with `practice-unresolved`, except on a confirmed decision (below).

A problem from a review fix whose fixer stopped holds `the fixer of NN.n
stopped: <why>` and `decision named: D<n>` or `decision named: none` before
its findings. With `D<n>`, read that decision in `plan.json` and set
`decision_confirmed` true when each listed finding's Action would change
what the decision settles, false otherwise. With `none`, and on every other
problem, set it null. A report of `unchanged` with `decision_confirmed`
true does not stop the run with `practice-unresolved`: the driver notes the
findings and keeps the decision and the fixer's why in the review file.

## A brief-review problem

A problem `brief-review: phase NN` comes from one review that read all the
phase's briefs together, before the phase is built. Each line under it is one
finding or one open item of the phase.

A finding is `<type> <stage ids>: <evidence> Recommendation: <recommendation>`.
The type is `contradiction`, two briefs that cannot both be built, or
`missing-contract`, behaviour that needs something of another module which no
contract lists.

Correct the stage briefs, including their `provides` and `uses`. Escalate a
finding that only `plan.json` can settle, such as a name that `existing` would
have to list.

An item is `<id> <text>: <answer>`, an `A` id for an assumption and an `N` id
for a note. The answer is one of:

- `change: <reason>`: change the briefs as the reason says, then settle the
  item.
- `unanswered`: settle the item.
- `stays open for the phase review: <reason>`: the check needs the built code.

## A stage-review problem

A problem `stage-review: stage NN.n` lists the findings of the review made
before that stage's commit, each with its ID, its `fix_paths` and what was
tried. That build's code is no longer in the tree; read it in the file named by
`Failed try's diff`. The stage gets this one revision and is then rebuilt. For this
problem, these limits replace "What you may change" and win over the rest of
this guide:

- Change only the `brief` of stage NN.n, so that a rebuild settles the
  findings. Raise its `revision` by one and run the plan check, as steps 1
  and 3 of "Raise revisions and check" say.
- Leave the phase's `notes` and `assumptions`, every other stage and all code
  as they are, and neither split the stage nor add a stage file. The driver
  undoes a revision that changes more and commits the stage's last version
  that passed its gate.
- When this brief alone cannot settle the findings, change nothing and report
  `escalate`. Set `open_choice` true when a finding turns on a choice the
  specification leaves open: the run then stops for the user to make it.

## Raise revisions and check

1. Raise `revision` by one in the brief of every stage whose brief you
   changed, whatever the change, prose included. A changed brief with an
   unchanged revision is an error from `plan-check.py` and `build-check.py`;
   a raised one lets every model pair be tried again.
2. Record each change and its reason in `phase.json`'s `notes`.
3. Use the plan check command in the driver's inputs with `<plan dir> --repo <repo> --phase NN`.
   For a manual revision select the checker as described in revising.md. Fix
   every error, until it reports no error. A headless reviser runs it when the
   project's rules allow it to; the driver runs it after the reviser anyway,
   and a revision that fails it is not built.

## Escalate instead of changing anything

Change nothing, and say why, when:

- the fix is above the phase: another phase, `plan.json` (a contract other
  phases use, an outcome, the architecture);
- the fix contradicts the approved specification or design, or is work the
  design lacks.

In the session, the first goes through revising.md on the whole plan and the
second to the user. A headless reviser only reports it.

## In the session, then

Before building the phase, run `build-check.py start <phase dir>`. Fix each
problem it prints (one JSON line each) and rerun until it exits 0. It also
refuses to start when a stage's file already has uncommitted edits: commit
or set them aside first, so they are not mistaken for the stage's work. On
resume, `start` keeps the existing record.

## Report

Your final answer is structured output, with these fields. A prepare report
has no `decision_confirmed` and no `open_choice`: leave both out.

- `result`: `revised` (stage files edited, revisions raised, `plan-check.py`
  reports no error, or not run and said so in `verified`), `unchanged`
  (nothing needed to change) or `escalate` (nothing was changed). A missing
  report counts as escalate.
- `decision_confirmed`: true or false when the Problem holds `decision
  named: D<n>`, as "A practice problem" says; null otherwise.
- `open_choice`: true only for `escalate` on a `stage-review:` problem, or a
  phase review's `practice:` problem, with a finding that turns on a choice
  the specification leaves open; null otherwise.
- `level`: for `escalate` only, `phase`, `spec` or `design`, where `phase`
  means the fix is above this phase; null otherwise.
- `reason`: for `escalate` only, `needs` (what is needed), `paths` (the
  files it needs, `[]` when none) and `why`; null otherwise.
- `files`: each stage file changed or added, as `path` and `change` (what
  changed and why, and its new revision).
- `verified`: `ran` (whether `plan-check.py` ran, and its summary line),
  `read` (the assumptions checked, with the evidence) and `unverified`.
- `deviations`: deviations from the problem or the brief, `[]` for none.
- `handoff`: at most 50 lines for the later sessions of this phase and of
  the phases that depend on it: findings the diff does not show, decisions
  made in the revision, where the helpers and tests you needed live. Not a
  summary of the diff. The driver keeps it; leave it empty when there is
  nothing to hand off.
- `process`: one sentence naming a concern with the plugin's instructions,
  packet, tools or checks (how the plugin worked, not the project's code),
  or null for none.
