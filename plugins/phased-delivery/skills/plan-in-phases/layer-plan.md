# Level 1: plan directions

## Your layer

Write plan.json, format 3, the first of three layers: the outcomes, the
decisions that span phases, the existing interfaces, and the phases with each
phase's contracts and files. Level 2 writes each phase's stages and level 3
each stage's brief, later and against the code as it is then, so write no
stage, kind, test, behaviour or load fact here. The driver runs
`plan-check.py` on your answer and sends back its problems; do not look for
it or run it.

The plan names a thing only if something outside the stage that builds it uses
it: another phase, existing code, the user or a file on disk. Those are given
exactly. Internals (private functions, branches, statement order) appear
nowhere, and no string holds code; names, signatures, routes and literal values
in backticks are fine.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `plan`
- Plan folder: the plan folder's path
- Spec: the specification's path
- Design: the design document's path
- Conventions: the path of the repository's CONVENTIONS.md, present only when
  that file exists
- Size: on a quick run, the quick limits: at most one work phase;
  plan-check refuses more
- Changed: on a resumed call, the bullets `{key, entry}` of entries changed since the last step (entry null for one
  removed) and `{doc, path}` of a document whose text changed, or `none`; a resumed call carries no Plan slice or
  Spec line
- Problems: the plan-check lines of the previous answer, on a retry, each followed by one JSON bullet per item
- Verdicts: on a fresh revise, the reviewer check's verdicts on the previous revise's answers, one JSON bullet
  `{id, verdict, reason}` each; answer each finding again in `finding_answers`
- Findings: on a revise, the architecture review's `now` findings, or the outline review's findings marked `plan`, or an outline's file request the driver could not list itself (type `files-request`, its `evidence` why the phase needs the path): each names in `files` a path no phase lists; add it to the `files` of the phase that edits it (the driver's gate checks it), each followed by one JSON bullet per item; a review's finding holds its `id`

The plan call answers in two steps of one session. The draft, from the lines
above, returns `plan`. When the driver finds readers for that draft, it marks
the draft drafted and sends an items step: its input is the line
`- Step: items` after the layer, then an Items line listing the reader items of
plan.json's `readers` that have no answer yet, one JSON bullet each (an earlier
answer stands while its item's `evidence` is unchanged): a tracked test file
(`file`) that imports a non-test file of phase `phase`. The items step returns
`reader_answers`, answering every listed item once as `{id, verdict, reason,
command, file}`: `affected` with `file` the item's own file, when the phase's
change reaches that test, or `not_affected` with an empty `file`; `command` is
empty and `reason` says why. With no item listed, `reader_answers` is `[]`. It
may also return `plan`, which then replaces the draft. The driver adds an
`affected` file to its phase's `files` as `edit`, `under 30`. A draft with no
readers gets no items step and is gated as it stands.

## Research for this layer

Research before you write a phase; do not draft a field and check it
afterwards. This layer reads wide and stops at the signature: every interface
the change touches and who uses it, and no function body.

Every turn re-reads the whole conversation, so each costs as much as
everything above it. Send the tool calls that do not need each other's output
in one message: every file the inputs already name, and every search whose
term you already know. Start a new turn only for a call whose input depends on
output you have not seen yet.

1. Read the spec and the design in full. The read limit does not hold for the
   spec, the design, CONVENTIONS.md and plan.json.
2. For each component, command, file or name they mention, find where it is
   defined by search and list what that file defines.
3. For each interface the change alters or relies on, open its definition,
   read its signature and docstring, and find its references. The files that
   use it are the candidates for a phase's `files` and for `existing`.
4. Read a body only when a requirement depends on what it does (an order, a
   format it writes, an error it raises), and then read that function whole.

What each field takes from the research:

- `existing`: write an entry with its definition open. `shape` is copied from
  the signature and `path:line` is that line.
- `files`: list a path to edit or delete only after you opened it, and take
  `lines` from the part of it the change rewrites.
- `provides`: before writing a new contract's `shape`, search for an existing
  interface of the same kind and read it; its entry in `existing` shows you
  did.
- `decisions`: when a decision rests on how the code works now, its `reason`
  names the `path:line`.
- `reader_answers`, in the items step: open each listed test file at its
  import and at one test that uses it before you answer, and name that line
  in `reason`.

A field that depends on code you have not opened is not written from the
spec's description of that code: open it, or, when the code cannot settle it,
return `questions`. Every later layer builds on this one, so a guess here
costs a revise of each.

The draft step does the research. The items step and a retry continue the
same session: use what you already read, and open only what the items or the
Problems lines name. On Findings, open what each finding cites first. On a
quick run no reviewer reads the plan after you.

## Plan the minimum

- Plan only what a named requirement of the spec or CONVENTIONS.md needs. Use the
  repository's mechanisms first, then the standard library or an installed tool.
- Each new file, component, setting, stored format or recovery path names, in
  a decision's `reason`, the requirement that cannot be met without it. A
  problem no requirement names gets no guard: note it there as a limit.
- On a revise, remove a finding's cause where that works before you add a mechanism.
- `plan-check.py` holds the plan to 8 new code files and 16 decisions, and each
  phase to 3 new code files and 14 contracts, or to `plan_limits` in the plan
  folder's `build.json`. On a quick run the plan holds at most 8 decisions,
  whatever `plan_limits` says. A new code file has action `create` and is no test,
  documentation or data file.
- The stage gate fails a code file that is new or grows and ends over 500 lines
  (`limits.file_lines`). When a change would take a file past that, plan
  its split by responsibility, one purpose per file, within the new-file limits.
- Return `questions`, recommending the alternative with the fewest new files, components and settings
  that meets every requirement, when the plan cannot meet these limits, or would replace how an existing
  part works or add a subsystem (a component with its own state or interface) the spec does not ask for.

## Output

One JSON object matching the call's schema: `plan`, the draft without the stored
`reader_answers` field; `reader_answers` at the top level from the items step; or
`questions`, each with its options, a recommendation and why, when the spec
leaves a choice open. A revise for the architecture review's `now` findings also returns
`finding_answers`, one answer per finding by its `id`, in the format of
revise-answers.md. The driver writes the files; edit no file.
