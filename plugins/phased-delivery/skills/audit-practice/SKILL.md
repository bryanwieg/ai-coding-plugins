---
name: audit-practice
description: "Audit a whole repository against the practice limits outside any plan: run audit.py to measure every listed non-test code file, rank the hotspots by their findings, have the structure reviewer suggest refactors for the top 10 on Claude or Codex, whichever has quota, and save the report to the persistent assessments folder. Use whenever the user asks to audit, measure or check an existing project's code quality, find its worst functions or files, or get refactor suggestions without a plan. Report-only: never edits, commits or plans anything in the repository."
---

# Audit practice

Measure a repository as it is now, with the measurer, the practice settings
and the reviewer guides the phased builds use, and save a ranked report of
its hotspots with refactor suggestions.

The skill reports only. It never edits, commits or plans a refactor in the
audited repository; the user decides what to do with the report.

## 1. List the models

List the models each tool, Claude and Codex, offers now in
`models-available.json`, in a new temporary folder outside the repository
(`mktemp -d`), in the format of
[model-selection.md](../plan-in-phases/model-selection.md), the same way
plan-in-phases does, `select-models.py available` included. Never write it
from memory.

## 2. Run the audit

Pick the report path:

```
${XDG_CONFIG_HOME:-~/.config}/phased-delivery/assessments/<repo>/audit-<YYYY-MM-DD>.md
```

where `<repo>` is the basename of the repository's top folder and the date
today's (UTC). If that file exists, use `-2`, `-3` and so on before `.md`.
Create the folders as needed.

Read the audited repository's `.phased-delivery/helpers.json`. When its
`linters` list is not empty, show the user each entry's `files` and
`command`, and ask whether the audit may run them: a command can be any
program, and this repository may not be the user's own. Pass `--no-lint`
unless the user agrees; with no answer, pass it. When the file is missing or
has no `linters`, ask nothing and leave `--no-lint` out. Then run, from any
folder:

```sh
python3 <plugin>/scripts/audit.py --repo <repo top> --review \
  --available <temporary folder>/models-available.json --out <report path>
```

`<plugin>` is this skill's folder two levels up. audit.py chooses the tool of
each review by quota, as the drivers do, and takes that tool's row for the
`pass` role, the one `select-models.py route <available file> --tool
claude-code|codex --role pass` prints. A review its tool refuses runs again on
the other tool. While every tool is out and one has a time it returns at, the
audit waits for it and says so on stderr; when none has, the report notes the
hotspots left as not reviewed, with each tool's reason and fix.
Add `--hotspots N` only when the user asks for a number other than 10. The measured part always
covers the length of every listed non-test code file in any language (no
documentation or data file), the other size limits only where a parser covers
the language (`.py` and `.go`), and, unless `--no-lint`
is passed, runs the registry's `linters` on the listed files their globs
match; the review covers the top N hotspots, one structure call each, every call in a
temporary copy of the repository's files.

Exit 2 means an invalid `.phased-delivery/helpers.json`, an `--out`
inside the repository or a `--repo` outside a git repository: report the
message to the user and stop. Any other non-zero exit: report its last
stderr line and stop.

## 3. Report

Delete the temporary folder. Tell the user, in at most 10 lines:

- the report's path;
- the top 3 hotspots with their scores;
- the count of passes the report notes as not reviewed, if any;
- the files listed under `## Not measured`, if any;
- the modules listed under `## Helper candidates`, if any.

The report stays in the assessments folder, outside git; do not commit or
copy it into the repository.
