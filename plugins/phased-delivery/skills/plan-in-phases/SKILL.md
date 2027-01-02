---
name: plan-in-phases
description: "Turn an approved specification and design into a complete phased implementation plan: JSON checked by a script and rendered to one self-contained phase.md per phase, each outlined into stages, whose briefs the build driver writes at prepare for a fresh agent to build without deciding anything other stages, code or the user see. Planning only; writes no code. Use whenever the user asks to plan, break down, phase, stage or sequence a feature, migration, rewrite or other multi-step change (\"plan this\", \"break this into phases\", \"write the implementation plan\", \"how should we build this in stages\"), or to review, fix or rework an existing phased plan or revise a phase after implementation finds gaps. Use proactively, without being asked, before writing code for any change, one-file and documentation-only changes included: its first step is a capped estimate (at most 5 files read) that sends a change it scores as light to a one-command form, so starting it costs little. Not for building the plan; that is implement-in-phases."
---

# Plan in phases

Turn the approved specification and design into the plan: `run-plan.py`
outlines every phase into stages, and each stage's brief is written at the
build's prepare step. This skill writes the plan only; [implement-in-phases](../implement-in-phases/SKILL.md) builds it.
Anyone implementing the plan, agent or person, must use the
implement-in-phases skill; every rendered `phase.md` says so in its header.

The user approves the specification and the design. First estimate how much
planning the change needs (below); a light change needs neither document, only
a short form. Before planning a quick or full plan, grill the user on them (see [grill.md](grill.md)); that is the time to ask.
After it, settle every remaining decision with the context at hand and write
it down. Ask the user again only when planning, review or implementation
shows the specification or design is wrong, incomplete or contradictory, or
that the work needs something the design lacks (a new component, dependency,
tool or external system). Give options and a recommendation.

## Estimate how much planning the change needs

Before grilling or reading further, make the quick estimate in
[mode-guide.md](mode-guide.md): sketch the change from the request and run
`scripts/plan-mode.py sketch` (`scripts/` is the plugin's, two directories
above this skill's directory), which stops when the mode is already certain;
otherwise list the terms, run `scripts/plan-mode.py locate`, read at most 5
of the files it lists, write the form and run `scripts/plan-mode.py score`.
Its limits are fixed so that it stays an estimate; do not read more to
improve it. Follow the mode it
prints, unless the user asked for a particular one:

- **light:** no grill, specification or plan driver.
  1. Take a new plan folder, one without `plan.json`, and write
     `models-available.json`, `models.md` and `build.json` there ("Write the
     models and build.json", below).
  2. Write the light form (mode-guide.md, "The light form") and run
     `scripts/plan-mode.py light FORM.json <plan dir> --repo .`.
  3. Build the phase folder it prints with
     [implement-in-phases](../implement-in-phases/SKILL.md).
- **quick:** grill, then run the driver below with `--size quick`: it plans
  `plan.json` with one work phase and adds the final docs phase, with `size`
  set to `quick` and the score in its evidence. No review reads the plan; the outline
  reviewer reads an outline that answers a routing candidate with `keep`. The
  plan's checks hold it to one work phase of at most 5 stages and to at
  most 8 decisions, which `plan_limits` does not raise.
  When `plan.json` passes, run `scripts/plan-mode.py rescore` on the plan
  (mode-guide.md, "Re-scoring"): on full, rerun the driver with `--size
  full`; on light, follow mode-guide.md, "Re-scoring".
- **full:** everything below, with `size` set to `full`.

Without Python, judge the mode from the tables in mode-guide.md by hand,
and say so in the evidence.

## Grill the spec and design

Read [grill.md](grill.md) now and follow all of it before phasing anything.

## Write the specification

The planner builds every outcome and decision of the specification. So before
the plan call the driver checks the format below, and a reviewer judges
whether the user's words or a project rule need each item. The specification
has these three headings, and may have others:

- `The user's words`: what the user asked for and answered, copied word for
  word. Your own wording does not go here: the reviewer takes this section as
  the evidence of what the user wants.
- `Outcomes`: at least one item.
- `Decisions`: the items may be none, but the heading is there.

An item is a top-level bullet that opens with its id, its mark and the date,
as in `- O1 (user, 2026-12-25). An address is blocked after 5 wrong
passwords.`, continued on indented lines. The id is `O` (outcome) or `D`
(decision) and a number no other item has or had: verdicts are counted by id,
so a removed item's id is never given to another. The mark is `user` when the
user asked for the item or chose it, `session` when you added it.

## Write the models and build.json

The plan folder `<plan dir>` holds `plan.json` and one folder per phase,
named `NN-short-name`, each with `phase.json` and one `NN.n.json` per stage;
`plan.md` and each `phase.md` are rendered from them. You write none of
these: the driver does. You write the files it reads first:

- `models-available.json`, listing the models each tool offers now, and
  `models.md`, with a section of picks and rows per tool, generated with the
  plugin's `scripts/select-models.py` from the plugin's `models.json` (see
  [model-selection.md](model-selection.md)).
  Never write either from memory. The session, Claude or Codex, first
  writes its own tool's entry from that tool, then runs `select-models.py
  available`, which adds an entry for each tool the file lacks. Either tool
  can be the session and run any of the drivers' calls; how a call's tool is
  chosen is in [codex.md](codex.md).
- `build.json`, from the project's instructions (CLAUDE.md, AGENTS.md and
  what they require of commits): `{"instructions": [repo-relative paths of
  the instruction files], "subject_suffix": "the required commit subject
  annotation, or empty", "trailers": ["each required commit trailer line,
  except one that names a model or tool as author, such as `Co-Authored-By`:
  the driver adds these lines to every commit, whichever model built it"],
  "suite": "the command that runs the whole test suite from the repository
  root, or empty for none"}`, every key present. When the project's pytest
  has pytest-xdist, add `-n auto` to `suite` so it runs in parallel. The
  phase driver runs `suite` separately from stage checks. Give a command
  that finishes within 240 seconds. Both drivers read `build.json` and stop
  without it.

`build.json` may also hold `helpers`, `limits`, `premium_reviser`,
`driver_briefs`, `reference`, `fail_level`, `stage_pairs` (`{"NN.n": "<model> <effort>"}`, a
row of `models.md` per stage where that stage's builds and fixes start the
ladder; a premium pin applies only while the premium cap has room),
`plan_pair` and `outline_pair` (`"<model> <effort>"`, a row of `models.md`:
`plan_pair` pins the level 1 planning calls to that row, `outline_pair` the
level 2 calls) and `check_rules` (format `practice settings`). The registry
is the repository's `.phased-delivery/helpers.json`, in the same format;
`build.json` entries override it by name and key. List under `helpers` each
helper the project's instructions or the registry name, as `{name, rules,
forbid: [regex], interface: {where, shows}, exempt: [glob]}`; add a shared
helper the plan creates to the registry; put in `exempt` the documents that
quote a `forbid` pattern. `limits` overrides the values the gate measures
against; `premium_reviser: false` turns off the premium reviser (the `top`
role's revise). `driver_briefs: false` gives every outline stage a brief
call; by default the phase driver writes the brief of a stage whose files
that carry load all have `lines` `under 30` and that is not of kind
`tests`. `reference: [glob]` names files the measurer never compares a
change against for duplicates and candidates: the old code a rewrite keeps
beside the new until it is removed. `fail_level: "medium"` makes a medium
measured finding fail the stage gate as a high one does; the default is
`high`. `check_rules: [{files: glob, tests: path}]` makes plan-check report a
`checks` error for an unbuilt stage that edits a file matching `files` (an
fnmatch glob, `*` crossing `/`) when no check command contains `tests`;
build.json's and the registry's lists are joined. `review_pair: "<model>
<effort>"`, a row of the plan's `models.md`, pins the phase review, the
architecture review and the spec review to that row, for a trial of a cheaper
reviewer; the phase review takes it only when it is a standard row that meets
the phase's needs, else its own pick. The driver halts when no offered row has
that name. `linters`, a list of `{files: glob, command: [argv], level}`, runs each
entry's `command` from the repository root, with each changed non-test file
matching `files` (an fnmatch glob) appended, and gives each
report line on an added or changed line as a `lint` finding of `level`
(`low`, `medium` or `high`, default `medium`); build.json's and the
registry's lists are joined, and a build.json entry replaces the registry's
entry with the same `files`. The build driver's test step also runs each
matching entry on the test files its writer created or changed, `.py` and `.go`
included (with no matching entry nothing runs): report lines on added lines go
to the writer's one resumed call, with the test reviewer's cuts or alone, also
when `test_review` is false, and a line still reported is a `structure` finding
of kind `lint` in `review-tests.json`.

## Run the plan driver

`scripts/run-plan.py` (in this plugin, two directories above this skill's
directory) plans the whole change in layers, each model call a headless
`claude` whose system prompt is its agent's guide followed by the
shared-guidance files that `AGENTS` in `pd/data/agents.py` declares for it:
[spec-reviewer.md](spec-reviewer.md), [layer-plan.md](layer-plan.md) and
[architecture-reviewer.md](architecture-reviewer.md) with the plan format,
[plan-format.md](../../shared-guidance/plan-format.md), [layer-outline.md](layer-outline.md) and
[outline-reviewer.md](outline-reviewer.md) with the outline format,
[outline-format.md](../../shared-guidance/outline-format.md), and [layer-brief.md](layer-brief.md), these three with the
[keep reasons](../../shared-guidance/keep-reasons.md); each also gets the
reading file, [reading.md](../../shared-guidance/reading.md), and the plan,
outline and brief agents the read limit,
[read-limit.md](../../shared-guidance/read-limit.md). A planning call
may not read the call folders under the plan folder's `runs/` or of its own
run, the layer sessions kept in `runs/sessions/` or its run's transcripts, nor
a Codex call Codex's session logs. Claude is barred by Read deny rules; Codex
is checked after the fact ([codex.md](codex.md)). The driver first checks the
spec's format, then has the spec reviewer give a verdict on each outcome and
decision that has no `keep` on its present text; an answer that fails its
check is asked for again in a new session, at most three calls in all. When
every item is kept, the driver goes on in the same run: it writes `plan.json`, gates it
with `plan-check.py`, runs the architecture review and its revise, then
writes, gates and reviews the outlines of work phases and legacy docs phases
with stage files. A phase whose own `plan.json` entries (its phase entry, a
decision or an outcome of its slice) changed after its outline was accepted is outlined again before
its review or the final check: on a rerun with `--size full` after a quick
plan, for one, when the architecture revise changed them. Stage
briefs are written later, by the build driver's prepare step. A phase outlined again after its review is reviewed
again. Paths inside the plan folder never make a finding a plan finding. Any other planning
call takes a draft step, then an items step in the same session that
answers the readers, routing candidates or items the draft raised; a draft
with none skips the items step. A call that fails its gate is retried by
resuming the failed session with the gate's problems, on the same model and
effort; the third failure is followed by one step-up try, a new session one
model step up. Every re-entry within 50 minutes of the layer session's last
step resumes that session, given what changed since, the revise after a
review included: the author revises its own draft. Each finding of a review
has an id (`AR1`, `OR02-1`), and the revise after the review answers every
now finding by it, `changed` naming the entries it changed or `disputed`
naming the `path:line` that shows the finding false. The driver gates the
answers by script: a missing answer, a `changed` entry that did not change, a
`disputed` answer with no line, or a listed repository file the revise did not
open fails the revise like any gate problem. The reads of every try of the
revise's session since the review count, so a resumed retry need not read a
file again; a step-up try and a fresh revise are new sessions and read each
listed file themselves. A revise that passes is judged
by the reviewer check, a step of the review's own session (a new session of
the review's agent after 50 minutes), which gives each answer a verdict
(`resolved` or `not resolved`, `withdrawn` or `upheld`) and any new now
finding in the changed entries. Every verdict `resolved` or `withdrawn` and no
new finding: planning goes on. Else a fresh revise follows, a new session on
the layer's routed pair given the findings and the verdicts, with its own
three tries and step-up try, and the reviewer check runs once more. A revise
for plan findings takes no answers and no check; nor does a revise of a
review stored before ids, whose findings hold none, which starts a new
session. Tries are counted apart for
a layer's draft, its file requests, its revise after a review and its fresh
revise; a file request the driver listed is no failed try. A call over 50
minutes after the layer session, one whose transcript is missing, the revise
of a step-up try and a fresh revise's first try start a new session with the
full input.
The session
holds no planning context: it never writes or edits a plan file, never
reviews, and never dispatches a planning call. The driver checks the usage
window before each call as the build driver does. Run it from the
repository with this command, as a background shell with its output
neither redirected nor piped (the user watches the live feed on its stderr,
and the driver keeps the same feed in `feed.log` in its work folder, named
on its first stderr line; do not read the feed into your own context, except
to investigate a problem: then read only the lines of the call or step
concerned, and that call's folder when they are not enough):

```
python3 <plugin>/scripts/run-plan.py <plan dir> --spec <spec> [--design <design>] [--repo <repo>] [--size full|quick] [--table <path>] [--allow-fable] [--work <dir>] [--report]
```

`--spec` is required; `--repo` defaults to the current directory; `--size`
defaults to `full`; `--table` names a models table other than the plugin's
`models.json`; `--allow-fable` lifts the premium model's weekly checks for the run;
`--work` sets the work folder (default `<plan dir>/runs/plan/<UTC time>`);
`--report` prints the planning report from `planning.json` and plans
nothing. The plan call copies the estimate's `plan-mode.py score` output
into `size` but is not given it, so before the first run write that output
into the spec under an "Estimate" heading. The report is on stdout. The
driver exits 0 (planned), 10 (halted) or 2 (bad usage, or a plan folder
without `models-available.json` or `build.json`: fix what it names).

## Answer a halt

On exit 10 read the halt in `planning.json` (the report prints it too):
`step`, `reason`, `detail` and `next`. Do what `next` says, then rerun the
same command; the rerun clears the halt and plans on from the files on
disk. Repeat until it exits 0. Never edit `phase.json` or a stage file to get past a halt; `plan.json` changes only as the `next` of an `outline-failed` halt, or of an outline's `questions` halt, allows, with the user.

- **`spec-format`:** the detail names each item or section of the spec that is
  not in the format of "Write the specification". Correct it and
  rerun.
- **`spec-verdicts`:** the detail lists the items without a `keep`, each with
  its verdict and reason, for you or for the user.
  - **For the session:** on `cut` remove the item, on `smaller` change it to
    the simpler version named. You may instead dispute a verdict, once, and
    only by quoting the user's words or a rule of an instruction file: add an
    indented line `Dispute: "the copied words"` to the item, with 8 or more
    characters of that text on the one line and none of your reasoning.
  - **For the user:** ask the user about each item, with the reason, the
    options and your recommendation. Copy the answer into `The user's words`,
    then change, keep or remove the item as it says. Do not dispute these.

  The rerun has the reviewer judge the listed items that remain, and any
  changed or new one. An item still without a `keep` after its second verdict
  is listed for the user, and the next rerun takes it as it then stands
  without another review: never rerun before the user has answered.
- **`spec-review-failed`:** three calls of the spec reviewer gave no answer
  that passed its check. Read the problems in the detail, remove their
  cause, and rerun; the tries start again.
- **`questions`:** a planning call asked questions, written to
  `questions.json` in the plan folder (`layer`, `phase`, `stage` and the
  questions, each with options and a recommendation). Ask the user each
  question with its options and recommendation, copy each answer into the
  spec's `The user's words` and record it as an item of `Decisions` marked
  `user` (or in the design when it changes the design), and rerun: the spec
  reviewer judges the new items, then the layer that asked is called again
  from the plan on disk and the updated spec. An outline call cannot change
  `plan.json`: when an answer to its question changes an entry there, change
  that entry with the user before the rerun. An outline that needs a file its phase does not list asks no
  question: it returns a file request, the driver lists the file in that
  phase's files (a plan revise lists it only when the plan then fails its
  check), and that phase's outline is called again, with no halt and no
  `questions.json`.
- **`plan-failed`:** `plan.json` failed its gate in three tries and one
  step-up try, or its revise after the architecture review did (the detail
  names both picks of a failed step-up try), or the reviewer check of the
  fresh revise still held a verdict `not resolved` or `upheld` or a new
  finding: the detail names each such finding id with its verdict and reason,
  and each new finding's id with its evidence. Read the problems or findings
  in the detail, settle their cause with the user in the spec or the design,
  and rerun; the rerun's tries start again.
- **`outline-failed`:** a phase's outline failed its gate in three tries and
  one step-up try (counting the `plan.json` revises its `depends` problems
  sent back; its file requests, whose plan revise failing its gate halts
  `plan-failed`, halt it after three), or its revise after the outline review
  did, or three outline reviews of the phase asked for a `plan.json` change, or the reviewer check of the fresh revise still held a verdict `not
  resolved` or `upheld` or a new finding: the detail names each such finding
  id with its verdict and reason, and each new finding's id with its
  evidence. Read the problems or findings, settle their cause with the user
  in the spec, the design or `plan.json`, and rerun.
- **Raising a limit:** after a `questions` halt or a `size-limit` problem, and
  only when the user approves the larger plan, record the answer in the spec,
  write only the approved keys into `build.json` and rerun: `plan_limits`
  (`new_code_files`, `decisions` on a full plan, `phase_new_code_files`,
  `phase_contracts`),
  or `limits.file_lines` for a file's length.
- **`models-stale`, `build-error`, `no-tool`, `stalled`, `review-capped`:** as
  implement-in-phases' halt table says; they mean the same here.

When the driver exits 0, report the plan to the user from its report:
the phases and their stages, each spec item that was cut or made smaller, so
that the user can have it restored, each review's findings and outcome, every
halt and how it was answered, and the open assumptions. Then the user starts
[implement-in-phases](../implement-in-phases/SKILL.md).

## Revising the plan

Whenever a review, a later phase's planning or implementation shows an earlier
decision is wrong, or the user asks to review, fix or rework an existing plan,
read [revising.md](revising.md) and follow it.
