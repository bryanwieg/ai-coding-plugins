---
name: assess-delivery
description: "Assess how a phased plan's planning and build went: run assess-run.py on the plan directory for the fact sheet (time, tokens by role, failures, halts, revisions, review findings, agents' process feedback, planning sessions, work by model), read the records and transcripts behind it, and write the fact sheet plus a Reading to the persistent assessments folder. Use whenever the user asks to assess, evaluate, review or judge how a plan's planning or build went, how effective or costly it was, or what to improve in the process; implement-in-phases runs it after the last phase. Report-only: never commits, never edits the plan, its records or the plugin."
---

# Assess delivery

Judge one plan's planning and build from its recorded facts, and save the
judgment where it outlives the plan: merged plans are deleted, with their
records.

The skill reports only. It never commits the assessment, and never edits a
plan file, a record, a transcript or a plugin file.

## 1. Gather the facts

Run, from the repository:

```sh
python3 <plugin>/scripts/assess-run.py <plan dir> --repo <repo top> --observed
```

Add `--transcripts DIR` only when the transcripts are not under
`~/.claude/projects`. It prints the fact sheet on stdout. With `--observed`
it also writes the observed levels, learned from every plan under the plan
directory's parent folder, to
`${XDG_CONFIG_HOME:-~/.config}/phased-delivery/assessments/observed-levels.json`,
and relearns the premium weekly budget's rates; both live outside any
repository. When the observed levels change, every plan's `models.md` goes
stale: `select-models.py check` exits 1 and the driver halts
`models-stale` until the plan's model table is written again
([model-selection.md](../plan-in-phases/model-selection.md), "The routing
table and the plan's model table"). Exit 2 means plan.json is missing or
unreadable: stop and tell the user.

Read every section: Plan, Time, Tokens by role, Failures, Halts, Revisions,
Review findings, Process feedback, Planning sessions, Work by model. A
section with nothing says `None.`; a value not recorded says `unknown`.

## 2. Read behind the facts

Before judging, read, where they exist:

- the `why` of each failed attempt and run, in the stage files and
  phase.json;
- under `<plan dir>/runs/<phase dir>/<UTC start>/`, each try folder's
  `stall.md` and `report.md` (runs/ is often deleted; say so if it is);
- each phase's `review.json`: findings and their outcome;
- the final message of each plan-review transcript listed under Planning
  sessions.

## 3. Write the Reading

Add a `## Reading` section after the fact sheet, with these headings in
this order. Each cites the fact sheet's numbers or the feedback lines it
rests on; where the data is too thin to judge, say so and how much there is.

- `### Effectiveness`: the `Clean` rate (stages accepted on the first
  dispatch and never fixed), against failed tries, fixes and review
  findings, per model as in Work by model.
- `### Efficiency`: tokens per `Clean` stage, counting wasted tokens and the
  tokens spent fixing; planning tokens against build tokens.
- `### Time`: where the elapsed time went: planning, model calls, review,
  and waiting on halts.
- `### Failures`: what the failed tries, stalls and halts had in common,
  from their why, stall.md and report.md.
- `### Agent concerns`: the Process feedback lines, grouped by what they
  raise, and whether the records bear them out.
- `### Revisions`: what the plan revisions and plan reviews changed and
  whether they paid off later in the build.
- `### Improvements`: the few changes to the plan, guides or model choice
  the evidence above supports, each naming its evidence.

## 4. Save it

Write the fact sheet followed by the Reading to

```
${XDG_CONFIG_HOME:-~/.config}/phased-delivery/assessments/<repo>/<plan>-<YYYY-MM-DD>.md
```

where `<repo>` is the basename of the repository's top folder, `<plan>` the
plan directory's basename and the date today's (UTC). If that file exists,
use `-2`, `-3` and so on before `.md`. Create the folders as needed. The
folder is outside git; do not commit or copy the file into the repository.

## 5. Report

Give the user the Reading and the saved file's path.
