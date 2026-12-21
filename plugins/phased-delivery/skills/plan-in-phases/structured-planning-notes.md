# Why planning uses JSON, checks and closed review types

Background for maintainers of this skill; the planner and the reviewer do
not need it. Changed 2026-11-23 (plugin 0.8.0). The measurements are in
`experiments/plan-pipeline/README.md` on the `plan-pipeline-poc` branch.

## What went wrong before

Planning a medium feature (built-in authentication for Fava) took up to 75
minutes and $60, and filled a whole usage window. Two things caused it:

1. **Briefs dictated code in prose.** Several directions each read as
   "settle everything": briefs a fresh agent can build "without further
   decisions"; "everything an agent would otherwise have to invent about
   structure or contracts must be" in the brief; "Work: the concrete
   changes, in order"; and a J score of 0 for "Work names every change".
   Together they left one way to comply: write the code as prose. A single
   phase reached 500 lines and 184 lines per brief before any review.
2. **The review ratcheted.** Its stop rule counted anything left for the
   builder as "guessing", so each round asked for more detail, and the next
   round checked that detail against the code: 50 to 96 turns per round,
   most of the run's cost.

Cutting those directions was not the answer: earlier cuts made the skill
plan worse. The fix replaces judgment words with things that can be
checked: fields with a fixed shape and a per-field guide (an outside view
only, no field for internals), a script that checks what needs no
judgment, and a closed list of review finding types.

## Measured effect

Same task, Opus at medium effort, blind grading out of 30:

| Version | Grade | Cost | Time |
| --- | --- | --- | --- |
| Prose plan, one session (Fable reviews) | 27 | $15 | 33 min |
| Prose plan, pipeline | 23 | $60 | ~75 min |
| JSON plan with checks and closed review, pipeline | 26 | $18 | ~25 min |

Review rounds fell to 1–2 minutes each and found only real problems. Every
remaining defect the grader found was one a script could catch; those
checks (quotes, citations, plan ids in phase files) were added.

## Replaced text, kept verbatim

The stage brief block and its last paragraph in phase-file-template.md:

```
Goal:            one sentence: what is true when done
Context:         what earlier phases and stages built that this uses, the
                 existing code it relies on (files and symbols read while
                 planning), and the design decisions that apply (link
                 spec/design sections; quote the few lines that matter)
Contracts:       interfaces, formats and names it must provide or use, exactly
Files:           exact paths it may create or change; nothing else
Work:            the concrete changes, in order
External inputs: trust boundaries it may check; "none" means no checks
Tests:           the exact tests it writes or turns on, each with its kind
                 (outcome, integration, unit) and what it proves; a unit
                 test also says why a run-through cannot cover it
Done when:       observable properties of the changed files
Out of scope:    nearby things it must not change
Model basis:     scores per model-selection.md, e.g.
                 J1 R1 C1 K0 P0 V1 S0 = 4 -> middle
```

Write decisions, not instructions to decide: "Decide how X works" is unfinished
planning. Exact code bodies need not be in the brief, but everything an agent
would otherwise have to invent about structure or contracts must be.

The stop rule in SKILL.md, "Review the written plan":

Repeat with a new reviewer after each round of fixes until a round finds
nothing that would leave a competent implementer guessing, stuck or building
the wrong thing. The plan does not have to be perfect; that is impossible.
It has to be enough that a competent agent can take over each stage, know
what to do and why, and not lose the spec's goals. Do not keep reviewing for
wording or style once that bar is met. If rounds keep finding new problems in
the same area, the design there is likely unsettled: stop and ask the user.

Later rounds are scoped and small fixes end them (user, 2026-12-05). In the
rewrite-3-measure plan, round 1 cost 7.4M tokens and found the plan's one
serious problem; rounds 2 to 5 cost 5.2M more for one `now` finding each,
each fixed inside one stage's brief, while planning as a whole (about 40M)
cost more than twice the build (17.6M). So a later round gets only the
changed phases and their dependents, and from round 3 a fix confined to one
brief is recorded in the phase's notes for prepare to check instead of
buying another round.

The opening of plan-reviewer.md's directions:

The goal is a plan that a competent agent can build stage by stage, knowing
what to do and why, without losing the specification's goals. It does not
need to be perfect. Report what would leave an implementer guessing, stuck
or building the wrong thing. Do not report wording or style.

plan-reviewer.md's report section:

## Report

List findings, most serious first. For each:

- **Severity:** `blocking` (an implementer would guess, get stuck or build
  the wrong thing) or `should fix` (a real problem a competent implementer
  would likely get past).
- **Where:** phase file and stage.
- **Problem:** what is wrong or missing.
- **Evidence:** the file, symbol or plan text that shows it.
- **Fix at:** the highest level it should be fixed (which phase and which
  contract or decision), and the recommended change.

End with one line: `Verdict: ready` if there are no blocking findings, or
`Verdict: not ready` with the count of blocking findings. If the same area
keeps failing across rounds, say so: the design there may be unsettled and
need the user.

Do not edit any files.

In model-selection.md, J = 0 read "Work names every change; the agent only
writes it out", and S was "Sequencing of the Work steps".

And the sentence before it in SKILL.md: "The reviewer reports gaps,
omissions, bugs, contradictions and bad assumptions, and may recommend
going back to change earlier phases, even their architecture." Bugs inside
one stage are now left to implementation, which reviews each phase's diff
once and gates each stage on its checks.

The skill's description said each phase is "split into stage briefs a fresh
agent can build without further decisions"; it now says "without deciding
anything other stages, code or the user see".

## Replaced by the planning mode estimate (2026-11-23)

The quick estimate in mode-guide.md and `scripts/plan-mode.py` replaced
this section of SKILL.md, which made every plan full unless all seven
criteria were shown and so chose full plans too often. Kept verbatim:

## Size the plan from the code

Every plan starts as a full plan. A plan may be small only after reading the
code proves it, never because the change feels small or familiar. Measure
first:

1. List every file the change will create or edit, tests included.
2. For every function, type, format or setting it changes, search for all
   its users and list them. Do not reason about who "probably" uses it.
3. Write down each assumption the change rests on and check it in the code.

The plan is small only if every one of these holds, each with evidence from
that reading:

- About five files or fewer change, inside one component or module.
- No contract used outside those files changes: no public or shared
  signature, data or file format, schema, configuration key, command-line
  interface, event, or persisted data.
- No architecture changes: no new component, service, layer or dependency,
  and no responsibility moves between components.
- No migration, no data written by older versions to handle, and no existing
  path to retire or switch over.
- No trust boundary is added or changed.
- Every assumption is verified now; none is open.
- The work fits one phase of at most three stages.

If any item fails or cannot be shown, write a full plan. Being unable to list
the users of something, or needing words like "probably" or "should be fine",
means the measuring is not done.

A small plan is lighter in structure only:

- One phase file, `01-short-name.md`, with the usual layout. It need not
  follow the skeleton-to-cutover progression.
- It adds a `Size` section listing the files, the users searched for and
  found, and each criterion above with its evidence.
- Reading the code, the Assumptions section, the Outcome tests section,
  complete stage briefs and the plan review are never skipped. The review uses a fresh subagent, who also
  re-measures the size: re-counts the files, re-searches the users and
  rechecks each criterion. A small plan often needs only one review round.

If the reviewer, later planning or implementation finds that any criterion
fails, the plan is no longer small: rewrite it as a full plan before building
further.


plan-reviewer.md lost these two, since only full plans are reviewed now:

- **Size:** if the plan claims to be small, re-measure it yourself: count the
  files, search for every user of the changed code and check each size
  criterion in plan-in-phases. Report any criterion that fails.

| `size-wrong` | the plan claims to be small and a size criterion fails on re-measuring | |

## The JSON is kept (2026-11-24)

Until now the JSON lived in a `.plan/` folder (`.plan/plan.json` and one
`.plan/NN.json` per phase) that the planner deleted once the plan was
reported; the rendered `NN-name.md` files were then the plan, and revising
edited their text. That left two homes for each fact as soon as a script
needed one: the build scripts read stage tables and briefs back out of
Markdown, and a revision could change the prose a person reads without
changing what a script reads.

Now the JSON is the plan's only source for its whole life: `plan.json`,
each phase folder's `phase.json` and one stage file per stage.
`plan-check.py` renders `plan.md` and each `phase.md`, which are never
edited by hand, and nothing deletes the JSON. Why:

- **One home per fact.** The scripts and the people read the same stage,
  so a revision cannot leave the two apart. Contracts live with the stage
  that provides them; the registry and the stage and outcome-test tables
  are built from the stage files instead of being repeated in `plan.json`.
- **Two writers never share a part of a file.** A stage file and
  `phase.json` are `{brief, record}`: planning and revising write `brief`,
  only the build scripts write `record`.
- **A changed brief is visible.** `record` keeps a hash of the brief each
  attempt built, so a brief changed without a higher `revision` is an
  error, and a built stage is reopened by revising its brief in place
  instead of adding a cleanup stage.

Plans in the old layout are not converted; the built ones keep their md
files as history.

## Phases are pieces, stages are levels (2026-11-27)

Until now a plan ran from skeleton to cutover: each phase was one level of
the whole goal (skeleton, interfaces, internals, integration), and
phase-kinds.md guided each kind of phase. So every phase touched every part
of the goal, and none could be built, reviewed or reasoned about alone. The
model now splits the other way. Decisions from the design grill:

- **Phases are pieces of the goal.** Each phase is a self-contained piece,
  such as the front end and the auth for a web server. This limits the
  surface area of each phase, and so of its review. Independence is a goal,
  not a rule: a phase that needs another declares it in `depends_on` in the
  JSON, and the checker enforces the declaration instead of warning about
  what looks shared.
- **The docs phase is never independent.** It lists every work phase in
  `depends_on`, so it waits for all the work it describes (the user's
  answer).
- **Stages are levels.** Inside a phase the levels are required in order,
  and adjacent levels may merge into one stage. A merged stage writes them
  as one `kind` string joined by `+` (such as `interfaces+internals`) to
  keep the schema flat. The order check runs along the build order, because
  `order` is a dependency graph, not a chain.
- **The guide's name teaches the model.** phase-kinds.md became
  stage-kinds.md, so its name says that levels are kinds of stage, not of
  phase.
- **One build order.** Stages are built in `order` by one plan-check.py
  function that the driver also calls, so the two always agree.
- **A budget stop is revised first.** A stage's first budget stop goes to
  the reviser, which may split an internals stage; a stage it leaves
  unchanged continues down the model ladder.
- **Review per phase.** Implementation reviews the phase's diff once and
  gates each stage on its checks, rather than reviewing every stage's diff.

## Load facts replaced the model basis (2026-12-03)

A brief's `model_basis` held seven scores (P, J, R, C, K, S, V), each 0 to
2, that the planner chose by judgment; the scores were added up, with
overrides, to pick a tier, and the tier a model. Plan reviews could only argue with a score, not check it,
and the scores drifted from the code as the plan was revised. Decisions:

- **Facts, not scores.** A brief's `load` records facts (pattern,
  choices, relies_on, semantics, after_run, retires) and each behaviour
  item a `target`; `pd.rules.load` counts the reasoning and thinking items, span,
  context lines and change lines from them, the files and citations. A
  plan reviewer reports a wrong fact as `load-fact-wrong`.
- **Needs are levels per dimension.** `pd.rules.load` maps the facts to coding,
  comprehension and context needs from 0 to 2, and a thinking need equal to
  the thinking-item count; the router matches them to each row's ratings
  in `models.json`, so no guide names a model.
- **Old briefs convert.** A brief with scores and no `load` is converted
  when read (reasoning from the scores at 2, thinking from K); the reviser
  writes its `load` when it next touches it.
- **A split stage counts its own load**, so each part routes by what it
  holds rather than by the original's.

## Tiers replaced benchmark levels (2026-12-04)

Routing compared candidates by levels from benchmark floors in a weekly
routing table, refined by levels observed over past builds. The
floors moved with every new top score, the observed levels needed 15
first builds per candidate before they counted, and a planner could not
see where a stage would route. Decisions:

- **A table of tiers.** The plugin's `models.json` holds a few rows, each
  with four one-sided ratings and a tier; a stage takes the lowest tier
  meeting its needs, and each role's pick is a tier rule.
- **Planners see the tier.** plan-check shows each stage's tier, each
  phase's tier mix and estimated cost, and warns `tier-near` when one need
  level keeps a stage off a cheaper tier, so a planner sizes stages for
  the cheapest tier where each stays a coherent unit (user, 2026-12-04).
- **Codex is a session and a builder.** `models.json` holds Codex rows and
  `models-available.json` an entry per tool; `select-models.py available`
  adds the entries a session did not write, and a build's tool is chosen
  as [codex.md](codex.md) describes.
