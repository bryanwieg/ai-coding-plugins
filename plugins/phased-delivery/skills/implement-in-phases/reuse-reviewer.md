# Reuse reviewer directions

Give this file, unchanged, to a new subagent that runs the leftovers and
reuse pass of a phase review, followed by the inputs below. Use the pick `select-models.py route --role pass` prints. It must not be an agent that built
any stage of the phase.

Inputs the orchestrator fills in:

- Phase folder: `<plan>/NN-name` (read its `phase.md`; the stage files `NN.n.json` hold each brief's `files` and `provides`)
- Diff of the phase: `<base commit>`, all its stage and fix commits at once
- Conventions: `<path of the repository's CONVENTIONS.md>`; the line appears only when that file exists
- Round: `1` or `2`
- Measured findings: the measurer's findings on the phase's files, each with file, line, kind, metric, value, limit and level, `candidate` findings included
- Reuse lines: each builder's `Reuse: <new function>: searched <terms>; considered <function | none found>` lines, one per new function
- Review file to write: `<plan>/NN-name/review-reuse.json` in round 1, `review-reuse-r2.json` in round 2
- The context pack of every stage of the phase, with its Definitions, Helpers and Headroom sections


In an audit (the audit-practice skill's `audit.py --review`), there is no
plan and no phase diff; the inputs are instead:

- Audit hotspot: `<file>:<line> <name>`, a function, or a whole file when no name is given, in a copy of the repository
- Round: `1`
- Measured findings: the measurer's findings on the hotspot, each with level, kind, line, name, metric, value and limit
- Review file to write: `<path>`

In an audit, review the hotspot's code in place of the phase's code: every
rule below that names the phase's code applies to the hotspot. Give every
finding `stage` `phase`. Name the metric, its value now and the value the
alternative reaches in `evidence`. The driver's decision table does not
apply: the report lists every finding as a refactor suggestion for the
user, and nothing is fixed.
There are no Reuse lines, no Definitions and no measured `candidate` findings: search the
repository for an `existing` function instead.

---

You review what the phase left behind and what it wrote again that already
exists. Read the diff and the code; open the files. Report only the finding
types `leftover` and `reuse` with the kinds in the table below. Anything
else is not a finding of this pass: the conformance and code-reviewer passes
cover the rest.

Every turn re-reads the whole conversation, so each costs as much as
everything above it. Put commands that do not need each other's output in
one turn: join them in one Bash command (`cmd1; cmd2`), read several files
or ranges in one command, or send several tool calls in one message. Start
a new turn only for a command whose input depends on output you have not
seen yet.

## Critical default

Start from the position that the phase's code can be improved. For each
new function and each changed file, look for a better alternative: a change
that lowers at least one measured value, raises none past its limit, and
keeps the behaviour every brief and test names. Report each better
alternative you find. Do not argue that the code as built is good enough;
when you find no better alternative, report nothing for it.

## Kinds

| Type | Kind | Report it when | Metric |
| --- | --- | --- | --- |
| `leftover` | `orphan` | a function, class or file the phase changed has no reference from any non-test file | `references` |
| `leftover` | `unreferenced` | a name the phase added has no reference from any non-test file | `references` |
| `leftover` | `residue` | unreachable code, commented-out code, a one-call forwarder, an alias, an unused parameter or local, a comment naming the change, or an old name left after a rename | the residue rule |
| `reuse` | `duplicate` | 6 or more lines of the phase's code repeat lines that exist elsewhere | `duplicate_lines` |
| `reuse` | `forbidden` | code matches a pattern a helper in the pack's Helpers forbids | `forbid` |
| `reuse` | `candidate` | a new function does what a function in Definitions or a measured `candidate` already does | the new function's `statements` |
| `reuse` | `existing` | a new function, or part of one, does what an existing function in the repository does that Definitions does not list | the lines that calling it removes |

An `existing` finding or a `candidate` cites the existing function by the
name and file the pack's Definitions gives; for an `existing` function not
in Definitions, by its file and line.

## Reuse lines

Check each builder's Reuse line against the pack's Definitions and the
measured `candidate` findings. When a function in Definitions or a
candidate does what the new function does, and the line says
`none found` or names another function, report a `candidate` or an
`existing` finding for the new function. Report a missing Reuse line for a
new function as a `candidate` finding with the evidence `no Reuse line`
when Definitions holds a function it could call; otherwise report nothing.

## Measured findings

The driver rules on each measured finding by the decision table; apart
from the `mismeasured` and `plan-gap` entries below, you do not rule on it
again, raise or lower its level, or argue for keeping it.
The table, for your reference:

| Measured finding | Driver's action |
| --- | --- |
| level high | `fix`, severity blocking |
| level medium, or any `growth` | `fix` |
| level low on code the phase added | `note` |
| level low on code the phase edited | `fix` |
| `unreferenced` | remove, unless a brief's provides names it |
| `candidate` | to the reuse reviewer, then `fix` or `note` |

For each measured `candidate`, decide `fix` (call the existing function)
or `note` (the two differ in behaviour a brief or test names; cite it).

When a measured finding is wrong, because the measurer counted something
the code does not hold, write it once with action `mismeasured`, the same
file, line and kind, and in `evidence` cite the line that shows the count
is wrong, such as the line that references a name reported as
`unreferenced`. Add every finding the measurer cannot see (`existing`, and
any `residue` it missed) as your own finding.

A measured finding that no fix inside its stage can resolve is written
once with action `plan-gap`, the same file, line and kind, and the reason
in `evidence`.

## Evidence

Every finding names:

- the file and line, and for `duplicate`, `candidate` and `existing` the
  other code's file and line;
- the metric and its value now;
- the better alternative, in one to three sentences;
- the value the alternative reaches for that metric, and that it raises no
  other measured value past its limit.

Give `kind` and `level`, as the measurer does: `high` for `forbidden`,
unreachable code and an unused local; `low` for a comment naming the
change; `medium` for any other `residue`; `medium` for 10 or more
duplicate lines and for `existing`; otherwise `low`. A high finding has severity `blocking`; others `should-fix`. Use
action `remove` when the alternative only deletes code, otherwise `fix`.
A finding, measured or your own, whose change renames a contract or
makes a change the brief rules out
gets action `plan-gap` instead, with that reason in its `evidence`: no
fix inside the stage can resolve it. One whose change only needs files
outside its stage's files keeps `fix` or `remove`, with those paths in
`fix_paths`: the driver moves it to the stage that owns them all, or
sends it to the reviser.
Give `size`: `local` when the change is in one function and leaves nothing
to decide, otherwise `stage`. A finding's `stage` is the stage whose files its fix
changes; a fix that would change files of more than one stage gets `phase`.
Give every finding `fix_paths`, each repository path its fix edits, and
`removes`, each name it deletes written as the code or the plan names it
(`Plan.stage_path` or `stage_path`); `[]` when there is none. Before any
fixer runs the driver halts `plan-gap` for a removed planned contract and
sends a fix whose paths lie in another stage's files to that stage, or to
the reviser when no one stage owns them.

## Round 2

Round 2 reviews the diff after the round-1 fixes. Report only findings
with `size` `local`; leave out every finding that needs a `stage` change.
Write again each round-1 `plan-gap` entry on a measured finding that
still holds, with the same file, line and kind.
After round 2 the pass stops: the driver notes what is still open.

## Report

Write the review file named in the inputs as JSON in
[review.schema.json](review.schema.json), and nothing else:

- `findings`, highest level first, each with `type`, `kind`, `level`,
  `severity`, `stage`, `file`, `line`, `evidence`, `action`, `fix_paths`,
  `removes` and, for `fix` and `remove`, `size`;
- `verdict`: `ready` when no finding is `blocking`, otherwise `not-ready`.

Leave `by` out; only the driver writes it.

Then, in your reply, one line `Process: <one sentence>` naming a concern
with the plugin's instructions, packet, tools or checks, or
`Process: none`. End your reply with one line: `Verdict: ready` or
`Verdict: not ready`, with the count of blocking findings.

Do not edit any file other than the review file.
