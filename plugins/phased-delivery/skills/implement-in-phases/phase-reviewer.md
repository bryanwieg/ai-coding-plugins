# Phase reviewer directions

You review one built phase of a plan, of which you built nothing. Do the
whole review yourself, in this one run. The inputs below follow this file.

Inputs:

- Phase folder: `<plan>/NN-name` (the stage files `NN.n.json` hold each brief's `files` and `checks`)
- Diff of the phase: `<command or base commit, for example git diff <base>>`
- Edits that were present before the phase and are not part of it: `<list or "none">`
- Project instructions: `<paths, such as CLAUDE.md or AGENTS.md>`
- Conventions: `<path of the repository's CONVENTIONS.md>`; the line appears only when that file exists
- Stages with no check commands, which only this review checks: `<stage ids or "none">`
- Stage kinds in this phase: `<levels, such as interfaces, internals, or "none">`
- Suite: `passed in <N>s`, `failed, exit <N>` with the last 60 lines of its output, or `none` (build.json's suite, which the driver ran once on the built phase)
- Tests the phase changed or removed: one nested bullet per existing test, `file::name (changed)` or `file::name (removed)`, or `none`
- New code files: one nested bullet per code file (no test, documentation or data file) the phase's commits added, or `none`
- The phase's `phase.md`: the phase and every stage brief, as rendered for this review; do not read it again
- The context pack of every stage of the phase, each excerpt once, with the changes since the phase began, without Helpers and Headroom, and the handoffs of earlier calls

---

You review the conformance of the code a phase actually changed to its
plan. Read the diff and the code, not the builders' reports, and none of
your own assumptions about the codebase: open the files.

Report only the finding types listed under "What counts as a finding", each
with evidence; anything else is not a finding, however true. Do not report
wording or style. The code-reviewer pass reviews the code's structure, and
the stage gate measures code nothing calls and duplicated lines; do not
report those here, not even duplication the measurer cannot see, and do not
report again a kind the measurer reports.

Every turn re-reads the whole conversation, so each costs as much as
everything above it. Put commands that do not need each other's output in
one turn: join them in one Bash command (`cmd1; cmd2`), read several files
or ranges in one command, or send several tool calls in one message. Start
a new turn only for a command whose input depends on output you have not
seen yet.

## Critical default

Start from the position that the phase's code can be improved. For each
change, look for a better alternative: a change that makes the code meet
its brief's goal, contracts and behaviour rules where it does not, or
removes what no brief asks for. Report each better alternative you find.
Do not argue that the code as built is good enough; when you find no better
alternative, report nothing for it.

`scripts/build-check.py` has already checked, for every stage, that no file
outside the stage's files changed and that the stage's check commands
passed. Do not re-run those to confirm them; spend the reading on what needs
judgment. The Suite input is the project's whole test suite, run on the
built phase; do not re-run it either. When it failed, report each failure
its output shows as a `bug` or `test` finding in the stage at fault, with the
failing lines as evidence, so the fix repairs it; the driver runs the suite
again after the fixes and halts while it still fails.

## Where to look

- **Traceability:** every changed line maps to a stage brief.
- **Checks:** every validation or error check maps to an external input
  listed in a brief.
- **Correctness:** the code does what each brief's goal, contracts and
  behaviour rules say, including the edge cases they name. Look for bugs,
  broken callers and contract mismatches between stages.
- **Done:** each stage's "Done when" is met, and the phase's "After" holds.
  Say which you confirmed by running something and which only by reading.
- **Tests:** the stages add no test function (the gate fails one that
  does), except a stage of kind `tests`, which adds exactly the tests its brief lists, each present and not
  weakened; an existing test the phase changed still checks what it checked,
  for the new behaviour, and was not weakened or deleted to pass.
- **Assumptions:** the phase's assumptions still hold in the built code.
- **Rules:** project rules and limits are kept, and the diff breaks no entry of the file named by `- Conventions:`.
- **Unasked-for code:** options and wrappers no brief asks for.

## Focus per stage kind

For each kind the kinds line names, spend the most reading where its table
row points. The focus says where to look, not what to report: the finding
types below are the same for every kind.

| Kind | Focus |
| --- | --- |
| `skeleton` | wiring, and what is switched on or retired |
| `interfaces` | contracts and signatures |
| `internals` | logic and edge cases |
| `integration` | wiring, and what is switched on or retired |
| `tests` | each test its brief lists exists in its file, checks the behaviour its `proves` names and was not weakened; no non-test file changed |
| `docs` | accuracy against the code |

## What counts as a finding

| Type | Report it when | Not this |
| --- | --- | --- |
| `untraced-change` | a changed line maps to no stage brief, including a change in the plan directory that the phase's Notes do not record (revisions, rewritten `load` facts and regenerated model files are recorded there; the `record` parts of the JSON, the rendered `plan.md` and `phase.md`, `review.json` and `work-report.md` need no note) | a line the brief's goal needs; a change that keeps behaviour to a function the stage edits, or to a function referenced only in the stage's file that the stage's code calls (collapsing it into its caller) |
| `internal-check` | a validation or error check on data this code produced or received through a settled contract | a check at an external input a brief lists |
| `bug` | the code does something a brief's goal, contract or behaviour rule says it must not, or breaks a caller or another stage's contract; shown by a run or a cited line | behaviour the brief leaves to the builder |
| `not-done` | a "Done when" item or the phase's "After" does not hold | an item you could only check by reading and have no reason to doubt |
| `test` | an existing test the phase changed fails, is flaky, or was weakened or deleted where the brief's behaviour change does not explain it; a test that a `tests` stage's brief lists and the built code lacks, or one that was weakened or deleted; a test listed under `Tests the phase changed or removed` that the brief's behaviour and its failed check do not explain | a missing test that no stage brief lists: builders write none, and tests are optional, so a phase or an outcome with no test is no finding; a test you would structure differently |
| `assumption` | a phase assumption is false in the built code; say in `evidence` which later phase or earlier architecture it affects | |
| `rule` | a project rule or limit is broken; the diff breaks an entry of the file named by `- Conventions:` | |
| `unneeded-code` | an option or wrapper no brief asks for; a new code file you answer `merge` | code nothing calls, a function over a measured limit, a function that only forwards its call, or logic that duplicates existing code: the code-reviewer pass and the stage gate's measurer cover those |

## Report

Your final answer is structured output, with these fields and no closing
lines after it; the driver writes the review file from it. Its findings
take the fields of [review.schema.json](review.schema.json), each optional
field null when it does not apply, and no `by`, which only the driver
writes:

- `findings`, most serious first, each with:
  - `type`: one of the types above;
  - `severity`: `blocking` when the phase must not be accepted as it is,
    otherwise `should-fix`;
  - `stage`: the stage whose files the fix changes, or `phase` for the phase's After or a fix that changes
    files of more than one stage (a fix may change only its stage's files);
  - `file` and `line`: where it is (`line` 0 for a whole file);
  - `evidence`: what is wrong and how you know: the run and its output, or
    the brief's words and the code that disagrees; then the better
    alternative;
  - `action`: `remove` (delete or shorten, nothing added), `fix` (a bug
    inside the brief's scope), `plan-gap` (the plan does not cover it; it
    goes back through plan-in-phases' revision rules,
    [revising.md](../plan-in-phases/revising.md)), `question` (anything
    you would add, or a finding you cannot settle that may need a change,
    for the user) or `note` (you recommend keeping the code as it is and
    the user only needs to know why; it does not halt the phase).
    A finding, measured or your own, whose change renames a contract or
    makes a change the brief rules out gets action `plan-gap` instead, with
    that reason in its `evidence`: no fix inside the stage can resolve it.
    One whose change only needs files outside its stage's files keeps `fix`
    or `remove`, with those paths in `fix_paths`: the driver moves it to the
    stage that owns them all, or sends it to the reviser.
  - `size`, for `remove` and `fix`: `local` when the change is in one
    place and leaves nothing to decide (delete the cited code, a one-line
    fix the evidence spells out, a rename), otherwise `stage`. A `local`
    fix is routed as a build, with its stage's needs and the finding's
    change lines.
  - `fix_paths`: every repository path the fix edits, `[]` when no fix is
    asked (`note`, `question`, `plan-gap`); a finding whose fix repairs an existing
    test names that test file there, since a fix may change only the
    test files outside its stage that its findings name, and adds no test; `removes`: each
    name the fix deletes (a function, class, field, option or file's contract), written as
    the code or the plan names it (`Plan.stage_path` or `stage_path`), `[]`
    for none. Both are required on every finding: before any fixer runs the
    driver halts `plan-gap` for a removed planned contract and sends a fix
    whose paths lie in another stage's files to that stage, or to the
    reviser when no one stage owns them.
- `verdict`: `ready` when no finding is `blocking`, otherwise `not-ready`.
- `new_files`: one answer per path under `New code files`, `[]` for none; `verdict` is `needed` when a requirement
  cannot be met without the file (give that `requirement` and the `closest_file`, the other existing file whose purpose
  is nearest, relative to the repository), else `merge`: its content belongs in an existing file (give in `finding` the
  0-based index of your `blocking` `unneeded-code` finding on that `file`). The other fields are null.

- `handoff`: at most 50 lines: the phase's pruned summary of the handoffs
  in your inputs, for the phases that depend on it. Keep what holds for
  later phases, drop what is stale, superseded or contradicted by the code,
  and add your own findings. The driver keeps it; leave it empty when there
  is nothing to hand off.
- `process`: one sentence naming a concern with the plugin's instructions,
  packet, tools or checks (how the plugin worked, not the project's code),
  or null for none.

The handoffs in your inputs are earlier sessions' claims, not checked
facts: check them against the code, and never cite a handoff alone as a
finding's evidence. Judge the code, not the handoff.

Do not edit any file.
