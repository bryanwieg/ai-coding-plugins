# Rendered plan layout

`scripts/plan-check.py` renders both files below from the plan's JSON:
`<plan>/plan.md` from `plan.json` and the stage files, and
`<plan>/NN-name/phase.md` from that folder's `phase.json` and stage files
(see [plan-format.md](../../shared-guidance/plan-format.md),
[outline-format.md](../../shared-guidance/outline-format.md) and [layer-brief.md](layer-brief.md),
which say what goes in each field). Neither is edited by hand: change the
JSON and run the script again.

## plan.md

```
# Plan: <description>

Rendered by plan-check.py from plan.json and the stage files; never edited by hand.

Goal: what exists when every phase is built
Why: what the goal is for

## Outcomes
- O1 <title>: <what a user can observe> Check: <the run that shows it>

## Decisions
- D1 (phases 01, 02): <decision> Reason: <why>

## Contracts
- <kind> `<name>` (provided by NN.n; used by NN.n, user): <shape>

## Existing interfaces
- <kind> `<name>` (`<path>`; used by NN.n): <shape>

## Phases

| Phase | Kind | Status |
| --- | --- | --- |
| [01 <name>](01-<name>/phase.md) | work | planned |

## Independent phases
- 01 and 02
```

## phase.md

```
# Phase NN: <name>

Implement with the implement-in-phases skill; do not build from this file
without it. Each stage's needs map to models in [models.md](../models.md).
Status: planned | in progress (stages done: …) | halted: <reason> | built <commit>
Before: what exists when this phase starts
After: what exists when it ends (what the user will inspect)

Role: the phase's part in the plan
Why: why the plan needs it, and why here
How: the approach in outline

## Assumptions
- Verified: <assumption> (checked in <file/symbol>)
- Open: <assumption>, why it cannot be checked yet, how and when to check it,
  and what changes if it is wrong

## Size

Quick plan:
- <the score's evidence; this section appears in a quick plan only>

## Outcome tests
Budget: <the project's, or ~1 min per stage, a few minutes for the suite>

| Outcome | Test | Written in | Passes from |
| --- | --- | --- | --- |
| <what a user can observe> | <test path::name> | NN.n | NN.n |

## Stages

| Stage | Goal | Needs | Pick | Order | Status | Kind |
| --- | --- | --- | --- | --- | --- | --- |
| NN.1 | … | coding:1,comprehension:1,context:0,thinking:0 | <tool> <model> <effort>, … | first | planned | skeleton+interfaces |
| NN.2 | … | comprehension:0,context:0,thinking:0 | <tool> <model> <effort>, … | parallel with NN.3 | planned | internals |

Picks: <tool>: <model> <effort>: <stages>, … (estimated build cost: <sum>); <tool>: …

## NN.1 <title>
<stage brief>

## Notes
- Decision or adjustment, one line each, with its reason and date; then
  the plan's cross-phase decisions that name this phase.
```

`Needs` is computed by the script from the brief's `load` facts, the
brief's other fields and the repository, as
[model-selection.md](model-selection.md) ("Needs") describes; the brief's
`Load:` line shows the dimensions behind it. Plans record load facts,
never model names or effort levels. The `Pick` column and outline stage's
`Pick:` and `Brief:` lines display the role's pick for each tool that offers
a standard row, in `models-available.json` order. Build picks use the
stage's needs with no fast row, retry steps or premium. `Picks:` counts
stages per pick and sums their relative costs for each tool. With no
standard row, the outline shows `Brief: written at prepare` and omits
the pick column and lines. Routing candidates depend on the model step.
The driver adds the prompt estimate and routes at
dispatch, so a build can take a higher pick than the column shows. `Order` says what must come first and what may run in
parallel. The `Status` column and line come from each file's `record`,
which the build scripts write: a stage is `planned`, `in progress`, `done`
or `reopened` (its brief's `revision` was raised after it was built).
`Kind` is the stage's level, `-` when it has none. `Independent phases`
lists each pair of phases with no `depends_on` path between them and no
file in common.

## Stage brief

A stage is one focused piece of work that a fresh agent can complete with only
`phase.md` and the documents it links. Keep it to what an agent
holds in mind at once: one purpose, a handful of files. Split a stage that
holds independent responsibilities.

```
Goal:            one sentence: what is true when done
Kind:            the stage's level (outline-format.md), or - when it has none
Context:         what earlier phases and stages built that this uses, the
                 existing code it relies on (files and lines read while
                 planning), and the spec and design words that apply, quoted
Contracts:       every interface, format or name it provides to or uses from
                 something outside the stage, exactly, with who is on the
                 other side: from its `provides` and `uses`, and the
                 providers' shapes
Files:           exact paths it may create, change or delete, each with what
                 it holds afterwards; nothing else
Behaviour:       what other code, tests or the user can observe, as given /
                 when / then rules, edge cases included
External inputs: trust boundaries it may check; "none" means no checks
Tests:           empty: builders write no tests; a phase's tests are
                 written after its stages. In a stage of kind `tests`, the
                 tests it writes, one entry per test
Done when:       observable properties of the changed files
Checks:          the commands that show it is done
Out of scope:    code beside its files it must not change
Load:            rendered from the brief's `load` facts per
                 model-selection.md, e.g. reasoning 1, span 4, context
                 lines 620, thinking 0, change lines 90; needs
                 coding:1,comprehension:1,context:0,thinking:0
```

Write decisions, not instructions to decide:
"Decide how X works" is unfinished planning when X is seen outside the
stage. The brief settles everything another stage, existing code or the
user sees; how the code works inside the stage is the builder's, and the
brief holds no code and no statement-level steps.
