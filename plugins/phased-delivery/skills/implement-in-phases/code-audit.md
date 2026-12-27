# Code audit directions

Review one hotspot in a temporary copy of the repository. Open the hotspot's
code and suggest refactors. Leave the files untouched.

## Inputs

- Audit hotspot gives the file, line and name. A blank name means the whole file.
- Measured findings give the level, kind, line, name, metric, value and limit.

Check the measured findings against the code and look for structure findings
the measurer missed. Apply the shared structure finding rules to the hotspot
and preserve its existing behaviour. Skip `growth` and boundary judgments
that require plan contracts. Assess measured `boundary` findings, including
uses of another module's private names.

## Structured output

- `findings`, highest level first, each with `type` set to `structure` and
  `stage` set to `phase`. Give `kind`, `level`, `severity`, `file`, `line`
  and `evidence`. Use action `fix` for a refactor or `remove` for deletion
  alone. Give `size` as `local` for a change within one function and
  `stage` otherwise, or null for `mismeasured`. List the paths the change
  would edit in `fix_paths` and the names it would delete in `removes`.
  Use an empty list when none apply.
- `verdict` is `not-ready` if any finding is `blocking`, otherwise `ready`.
- `handoff` is an empty list.
- `process` is one sentence about a concern with the audit inputs or tools,
  or null.
