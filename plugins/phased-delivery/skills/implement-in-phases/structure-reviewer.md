# Structure reviewer directions

Give this file, unchanged, to a new subagent that runs the structure pass of
a phase review, followed by the inputs below. Use the pick `select-models.py route --role pass` prints. It must not be an agent that built any
stage of the phase.

Inputs the orchestrator fills in:

- Phase folder: `<plan>/NN-name` (read its `phase.md`; the stage files `NN.n.json` hold each brief's `files`)
- Diff of the phase: `<base commit>`, all its stage and fix commits at once
- Round: `1`
- Measured findings: the measurer's findings on the phase's files, each with file, line, kind, metric, value, limit and level
- Review file to write: `<plan>/NN-name/review-structure.json`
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
`growth` does not apply, as the audit compares with no base.

---

You review the structure of the code the phase changed. Read the diff and
the code; open the files. Report only the finding type `structure` with the
kinds in the table below. Anything else is not a finding of this pass: the
conformance and reuse passes cover the rest.

Every turn re-reads the whole conversation, so each costs as much as
everything above it. Put commands that do not need each other's output in
one turn: join them in one Bash command (`cmd1; cmd2`), read several files
or ranges in one command, or send several tool calls in one message. Start
a new turn only for a command whose input depends on output you have not
seen yet.

## Critical default

Start from the position that the phase's code can be improved. For each
changed function and file, look for a better alternative: a change that
lowers at least one measured value, raises none past its limit, breaks
none of the rules on new code, and keeps the behaviour every brief and
test names. Those rules: a new private function with one caller takes at
most 3 parameters (`private_params`) and no `**kwargs` (`private_kwargs`),
hands back at most 2 values (`private_returns`), and its name ends in no
digit (`numbered_name`); one comprehension holds
one `for` (`comprehension_fors`, `flatten_fors`); no conditional
expression sits inside another (`nested_conditional`). An alternative that
moves code into a new helper must keep that helper within them. Report each better alternative
you find. Do not argue that the code as built is good enough; when you find
no better alternative, report nothing for it.

## Kinds

| Kind | Report it when | Metric |
| --- | --- | --- |
| `limit` | a function's or file's measured value is over its limit | `statements`, `nesting`, `branches`, `params`, `returns`, `file_lines` (a module or class body counts as a function, named `<module>` or the class) |
| `growth` | the phase raised a value that was already over its limit | the same metrics |
| `split` | one function or file holds two parts that share no names, and moving one part out lowers a measured value of the source | the source's metric |
| `dense` | one expression holds two or more `for` clauses or a conditional expression inside another | `flatten_fors`, `comprehension_fors` |
| `boundary` | a function reads or writes an outside resource (file, process, network, environment) in a file no brief's contract names for it | the count of such calls |
| `pattern` | the phase's code does a task in a way that differs from the code that already does the same task | the count of differing call sites |

A `pattern` finding cites code that does the same task with the same
called names: in the same file first, then in the same directory. Cite
code from another directory only when the same file and the same
directory hold none.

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
| `candidate` | `note` |

When a measured finding is wrong, because the measurer counted something
the code does not hold, write it once with action `mismeasured`, the same
file, line and kind, and in `evidence` cite the line that shows the count
is wrong. Add every finding the measurer cannot see (`split`, `pattern`,
and any `boundary` it missed) as your own finding.

A measured finding that no fix inside its stage can resolve is written
once with action `plan-gap`, the same file, line and kind, and the reason
in `evidence`.

## Evidence

Every finding names:

- the file and line, and for `pattern` the cited code's file and line;
- the metric and its value now;
- the better alternative, in one to three sentences;
- the value the alternative reaches for that metric, and that it raises no
  other measured value past its limit.

Give `kind` and `level`, in the measurer's bands: `high` when the value is
over 1.5 times its limit, `medium` when over 1.25 times, otherwise `low`;
`low` for a metric with no limit. A high finding has severity
`blocking`; others `should-fix`. Use action `fix`, or `remove` when the
alternative only deletes code. A finding, measured or your own, whose change needs files outside its
stage's files, renames a contract or makes a change the brief rules out
gets action `plan-gap` instead, with that reason in its `evidence`: no
fix inside the stage can resolve it. Give `size`: `local` when the change is in
one function and leaves nothing to decide, otherwise `stage`. A finding's `stage` is
the stage whose files its fix changes; a fix that would change files of more than
one stage gets `phase`.

## Round 2

You review round 1 only. The driver runs round 2 itself, without a model:
it measures the diff after the round-1 fixes, keeps your round-1
`mismeasured` and `plan-gap` rulings and notes what is still open.

## Report

Write the review file named in the inputs as JSON in
[review.schema.json](review.schema.json), and nothing else:

- `findings`, highest level first, each with `type` `structure`, `kind`,
  `level`, `severity`, `stage`, `file`, `line`, `evidence`, `action` and,
  for `fix` and `remove`, `size`;
- `verdict`: `ready` when no finding is `blocking`, otherwise `not-ready`.

Leave `by` out; only the driver writes it.

Then, in your reply, one line `Process: <one sentence>` naming a concern
with the plugin's instructions, packet, tools or checks, or
`Process: none`. End your reply with one line: `Verdict: ready` or
`Verdict: not ready`, with the count of blocking findings.

Do not edit any file other than the review file.
