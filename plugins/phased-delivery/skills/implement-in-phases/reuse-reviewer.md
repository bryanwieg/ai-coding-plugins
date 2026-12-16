# Reuse reviewer directions

Give this file, unchanged, to a new subagent that runs the leftovers and
reuse pass of an audit (the audit-practice skill's `audit.py --review`),
followed by the inputs below. Use the pick `select-models.py route --role pass` prints.
A phase review has no such pass: the build driver does not use this file.

Inputs the orchestrator fills in:

- Audit hotspot: `<file>:<line> <name>`, a function, or a whole file when no name is given, in a copy of the repository
- Round: `1`
- Measured findings: the measurer's findings on the hotspot, each with level, kind, line, name, metric, value and limit
- Review file to write: `<path>`

There is no plan and no diff: every line of the hotspot counts as new
code. The report lists every finding as a refactor suggestion for the
user, and nothing is fixed.

---

You review what the hotspot's code leaves behind and what it writes again
that already exists. Read the code; open the files. Report only the
finding types `leftover` and `reuse` with the kinds in the table below.
Anything else is not a finding of this pass: the audit's structure pass
covers the rest.

Every turn re-reads the whole conversation, so each costs as much as
everything above it. Put commands that do not need each other's output in
one turn: join them in one Bash command (`cmd1; cmd2`), read several files
or ranges in one command, or send several tool calls in one message. Start
a new turn only for a command whose input depends on output you have not
seen yet.

## Critical default

Start from the position that the hotspot's code can be improved. For each
function of the hotspot, look for a better alternative: a change that
lowers at least one measured value, raises none past its limit, and keeps
the behaviour its callers and tests rely on. Report each better
alternative you find. Do not argue that the code as it stands is good
enough; when you find no better alternative, report nothing for it.

## Kinds

| Type | Kind | Report it when | Metric |
| --- | --- | --- | --- |
| `leftover` | `orphan` | a function, class or file of the hotspot has no reference from any non-test file | `references` |
| `leftover` | `unreferenced` | a name of the hotspot has no reference from any non-test file | `references` |
| `leftover` | `residue` | unreachable code, commented-out code, a one-call forwarder, an alias, an unused parameter or local, a comment naming a change, or an old name left after a rename | the residue rule |
| `reuse` | `duplicate` | 6 or more lines of the hotspot repeat lines that exist elsewhere | `duplicate_lines` |
| `reuse` | `forbidden` | code matches a pattern a registered helper forbids | `forbid` |
| `reuse` | `existing` | a function of the hotspot, or part of one, does what another function in the repository does | the lines that calling it removes |

Search the repository for an `existing` function; cite it by its file and
line.

## Measured findings

Do not report a measured finding again. When a measured finding is wrong,
because the measurer counted something the code does not hold, write it
once with action `mismeasured`, the same file, line and kind, and in
`evidence` cite the line that shows the count is wrong, such as the line
that references a name reported as `unreferenced`. Add every finding the
measurer cannot see (`existing`, and any `residue` it missed) as your own
finding.

## Evidence

Every finding names:

- the file and line, and for `duplicate` and `existing` the other code's
  file and line;
- the metric and its value now;
- the better alternative, in one to three sentences;
- the value the alternative reaches for that metric, and that it raises no
  other measured value past its limit.

Give `kind` and `level`, as the measurer does: `high` for `forbidden`,
unreachable code and an unused local; `low` for a comment naming a
change; `medium` for any other `residue`; `medium` for 10 or more
duplicate lines and for `existing`; otherwise `low`. A high finding has
severity `blocking`; others `should-fix`. Use action `remove` when the
alternative only deletes code, otherwise `fix`. Give every finding `stage`
`phase`, and `size`: `local` when the change is in one function and leaves
nothing to decide, otherwise `stage`. Give every finding `fix_paths`, each
repository path its change edits, and `removes`, each name it deletes
written as the code names it; `[]` when there is none.

## Report

Write the review file named in the inputs as JSON in
[review.schema.json](review.schema.json), and nothing else:

- `findings`, highest level first, each with `type`, `kind`, `level`,
  `severity`, `stage`, `file`, `line`, `evidence`, `action`, `fix_paths`,
  `removes` and, for `fix` and `remove`, `size`;
- `verdict`: `ready` when no finding is `blocking`, otherwise `not-ready`.

Leave `by` out.

Then, in your reply, one line `Process: <one sentence>` naming a concern
with the plugin's instructions, packet, tools or checks, or
`Process: none`. End your reply with one line: `Verdict: ready` or
`Verdict: not ready`, with the count of blocking findings.

Do not edit any file other than the review file.
