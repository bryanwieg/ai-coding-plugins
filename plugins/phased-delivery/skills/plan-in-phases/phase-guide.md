# phase.json and the stage files: field guide

Each phase is a folder `<plan>/NN-name/` holding `phase.json` in
[phase.schema.json](phase.schema.json) and one stage file per stage,
`NN.n.json` in [stage.schema.json](stage.schema.json).
`scripts/plan-check.py` checks them against this guide and against
`plan.json`, and renders the folder's `phase.md` in the layout of
[phase-file-template.md](phase-file-template.md). The JSON is the plan for
its whole life: it is kept, and `phase.md` is never edited by hand. Each
fact has one home: the cross-phase decisions and the existing interfaces
are in `plan.json`, and a stage's order, files, contracts and tests are in
its stage file only. Each field below has its directions, its limit and an
example. The examples use an unrelated feature (login rate limiting in a
web app) so they show form, not content.

**Both kinds of file have two parts, `brief` and `record`.** Planning and
revising write only `brief`. The planner never writes `record`: it leaves
it `{}`, and only the build scripts fill it (see "record" at the end).

**The one rule behind every field:** the plan names a thing only if
something outside its stage uses it: another stage, a test, existing code,
the user, or a file on disk. Those things are given exactly. Anything only
the stage's own code uses (private functions, local variables, branches,
loops, the order of statements inside a function) has no field and does not
appear anywhere. The builder writes it. Write decisions, not instructions
to decide: "decide how X works" is unfinished planning when X is seen
outside the stage; when X is seen only inside it, leave it out entirely.

The rendered phase file stands alone: never cite the decision ids
`plan.json` uses (D3); name the decision instead. Cite the repository's
code, spec and design.

No string holds code: no code blocks, and no expressions such as
`a.get(b) or c`, `if x is None`, `return foo(bar)`. Names, signatures,
routes, keys and literal values in backticks are fine. `checks` holds
commands and a contract's `shape` holds signatures; both are exempt.

# phase.json: brief

## role, why, how
One or two sentences each. `role`: the phase's part in the plan, what it
adds to the phases before it. `why`: why the plan needs this phase, and
why here in the order. `how`: the approach in outline, as the stages take
it; no internals.

## before / after
What exists when the phase starts and ends, as things the user can inspect.
At most 6 sentences each.
- Good: "After: with auth on, five failed logins from one address within a
  minute get 429 for the rest of that minute; the counter is in memory."
- Bad: listing which functions call which, or how the counter is stored
  line by line.

## assumptions
`text`: one sentence each. `status` `verified`: `evidence` is the
file:line or symbol read. `status` `open`: `evidence` says why it cannot
be checked yet, how and when to check it, and what changes if it is wrong.

## test_budget
The project's test time budget for this phase (see test-planning.md).

## notes
Decisions and adjustments that affect only this phase, one line each, with
the reason and the date. Cross-phase decisions live in `plan.json` and are
added to every phase they name when rendered.

# Stage file: brief

One file per stage, named by the stage's id: `NN.n.json` in the folder of
phase NN, numbered from 1 in build order. `--outline` checks the first
seven fields below (`revision` to `uses`; `kind` in full plans only) before the rest is written.

## revision
A number. Planning starts every stage at 1. Every later change to a
brief, prose alone included, raises it by one; the script keeps a hash of
each brief that was built and reports a brief that changed without a
higher `revision`.

## title
A few words; it heads the stage's brief in `phase.md`.

## kind
The stage's level, per [stage-kinds.md](stage-kinds.md): `skeleton`,
`interfaces`, `internals`, `integration` or `docs`, or a run of two or more
adjacent levels in that order joined by `+` when one stage covers them
(`skeleton+interfaces`, `skeleton+interfaces+internals`). `docs` stands
alone and belongs to the docs phase only. Optional in the schema; required
in full plans, not in quick ones. The check runs along the phase's build
order: a stage's first level may not be earlier than the last level of any
stage built before it in the phase, and parallel partners share a position.
- Good: `"kind": "skeleton+interfaces"` as the first stage of a phase with
  two or more internals stages, then `"kind": "internals"` for each area's
  stage (stage-kinds.md, Opening stage).
- Bad: `"kind": "interfaces"` after a stage of kind `skeleton+internals`; two
  `internals` stages in a phase with no opening stage before them.

## order
`first`, `after NN.n` or `parallel with NN.n`, naming a stage that comes
before it. Order a stage after the stage it depends on, not after the
previous one by habit; the script warns when a stage is ordered after one
it uses nothing from and shares no file with.

## files
Every path the stage may change, with `action` `create`, `edit` or
`delete`, and `lines`: your estimate of lines added plus removed in that
file, `under 30`, `30-150` or `over 150`. The stage has no `lines` of its
own; a quick plan is re-scored from these (mode-guide.md, "Re-scoring"). Edit and delete paths must exist (or be created by an earlier
stage); create paths must not. Stages that run in parallel share no file.
`role` is one sentence naming the contracts the file holds afterwards.
An internals stage's edits should add up to about 100-300 changed lines by
these estimates, so it groups the edits of one area or file (stage-kinds.md,
Internals).
- Good: `{"path": "app/ratelimit.py", "action": "create", "role":
  "holds check_rate and the RateLimited error", "lines": "30-150"}`
- Bad: a role listing the edits inside the file step by step.
- A stage that removes the last use of a definition in another file lists
  that file and its tests, so the definition goes in the same stage.

**Budget.** An edited file weighs 0.5 for `under 30`, 2 for `30-150` and 5
for `over 150`; a created or deleted file weighs half that. A stage's
weight is the sum over its files, and the script rejects a stage over 12:
one call must hold it, and size is not a reason for a bigger model. Edits
of `under 30` to several files belong in one stage, since at 0.5 each they
fit the budget together. Split a stage over the budget:
- by contract or by behaviour, one stage per part;
- mechanical edits (renames, copy-the-pattern changes) in their own stage
  with the example named as its `pattern`. That removes only the
  no-pattern reasoning item: span, context lines, untested files and the
  other items still count, so the stage routes to a lower tier only when
  its needs drop (model-selection.md, "Needs");
- an edit of over 150 lines to one existing file in a stage alone;
- tests with the behaviour they prove, never in a stage of their own;
- a format change across many files as expand, migrate, contract: accept
  both forms, move the users, then drop the old form.

**Size for the cheapest tier.** Size each stage for the cheapest tier where
it stays a coherent unit with its own contract and test (model-selection.md,
"Roles"). When the plan folder holds `models-available.json`, plan-check
shows each stage's `build` row in the Tier column of `phase.md`, prints a
`needs` line per need naming the facts behind it, and finds the routing
candidates that hold, which a format-3 plan answers in `kept` and
`answers` (model-selection.md, "Needs lines and candidates"). Split a
stage for a tier only when every part drops a tier and each
part stays at the `small-stage` size (80 non-test lines) or shares no file
or contract with the others; otherwise keep the stage and its tier.

## provides
Every interface, format or name this stage builds that something outside
it uses. The contract lives here, with its provider, and nowhere else; the
script builds the registry in `plan.md` and each brief's Contracts lines
from these lists. `shape` is the exact outside view, nothing more:

| kind | shape holds |
| --- | --- |
| function, class | full signature with types: `check_rate(addr: str, now: float) -> bool` |
| route | method, path, inputs, every status and its body: `POST /login` form `user`, `password`; 302 to `next` on success, 429 Problem Details `{"title": "TooManyAttempts"}` when limited |
| format | the fields, types and an example value |
| config | key, type, default, where it is read |
| error | the exception or status, when it is raised, what the caller sees |
| event, cli | name, arguments, exit codes, output |
| test-helper | signature of a helper tests share |
| other | anything else seen outside the stage; `other_reason` says what it is |

One contract per `name`: `A / B` is two contracts, and no two stages
provide the same name. `shape` limits, in characters: function, class,
error, test-helper 200; config, event, cli 300; format 400; route 500. A
shape that needs more is describing internals: move what others observe
into `behaviour`, and drop the rest. `other` is for a real interface no
kind fits; the checker reports every use.

`used_by` names only the users outside the plan's stages: existing
non-test files, `user` or `disk`. Stages that use the contract are not
listed here; they name it in their `uses`, and the script derives them.
Tests do not count as users (except for `test-helper`): what a test
observes goes in `behaviour`, and the test in `tests`. A thing no stage
uses and nothing in `used_by` uses other than tests is internal: leave it
out. A function's decision rules are not a contract, even when tests check
them; they are `behaviour`.
- Good: `{"kind": "function", "name": "check_rate", "shape":
  "check_rate(addr: str, now: float) -> bool; True when the attempt is
  allowed", "used_by": ["app/views.py"]}`
- Bad: a contract for `_prune_old(window)`, a private helper only
  `check_rate` calls; or a shape that says how `check_rate` loops over the
  timestamps.

## uses
The names of the contracts this stage relies on: each is a name in an
earlier stage's `provides` or in `plan.json`'s `existing`. The provider
stage is built before every stage that uses it; the script checks both.

## goal
One sentence, at most 250 characters: what is true when done.

## context
- `builds_on`: what earlier stages or phases built that this one uses, one
  entry each: `source` the stage id, `what` a line naming the contract.
- `code_read`: existing code this stage relies on, read while planning.
  `where` is `path:line` or `path:start-end`; `shows` is a few words that
  appear on those lines (a name, a key, a signature fragment), so the
  script can confirm the citation; `fact` is one sentence of what is there
  that matters. At most 8.
- `design`: spec or design sections that apply: `doc` (`spec` or
  `design`), `section`, and `quote`, the words that matter copied exactly.
  The script looks for the quote in the document; a paraphrase is not a
  quote, so write it in `builds_on` or a behaviour rule instead. At most 4.

## behaviour
The behavior other code, tests or the user can observe, as `given` /
`when` / `then`, edge cases included. At most 8 items. Each item is a rule
a test could check, not a step of the code.
- Good: given 5 failed attempts from one address in the last 60 s, when a
  sixth arrives, then `check_rate` returns False and the login view answers
  429.
- Bad: "then iterate the deque, pop entries older than now - 60, compare
  len to 5".

Each item carries `target`: the one function, class, file or contract the
item's rule is checked against, written the same way in every item that
shares it (`check_rate`, `app/ratelimit.py`). Three or more items with one
`target` count as a reasoning item, and five or more items count as a
thinking item (model-selection.md, "The five dimensions"); keep to four
items when the fifth is not new behaviour.
- Good: `{"given": "5 failed attempts ...", "when": "a sixth arrives",
  "then": "check_rate returns False ...", "target": "check_rate"}`

## external_inputs
Trust boundaries this stage may check: data from something this code does
not control. `source`, the `check`, and what happens `on_failure`. An empty
list means no checks. Data from this code or a settled contract gets none.

## tests
Every test the stage writes, turns on, keeps passing or deletes: `test` as
`path::name` (see test-planning.md), `kind` (`outcome`, `integration`,
`unit`), `action` (`writes`, `turns on`, `keeps passing`, `deletes`) and
`proves`, what it proves. A unit test also says in `why_unit` why a
run-through cannot cover it.

An outcome test is written once and made to pass once. The stage that
writes it sets `outcome` to the id of the outcome in `plan.json` it shows.
When a later stage makes it pass, that stage lists the same `test` with
action `turns on`; otherwise it passes from the stage that writes it. The
script builds each phase's outcome-test table from these entries and
reports an outcome with no test.

## done_when
Observable properties of the changed files: commands that pass, behavior a
test shows. At most 6.

## checks
The commands that show the stage is done, one per entry, exactly as they
are run from the repository root. A command must exist in the project (a
make target, a script in the package file); cite where it is defined in
`code_read`. An empty list means nothing is run.

Checks run the stage's own tests, within the stage's test budget (see
[test-planning.md](test-planning.md)), not the whole suite: the whole suite
is `build.json`'s `suite`, which the driver runs once per phase, and
plan-check rejects a stage check equal to it. Select the tests the stage
writes or changes (`file::test`, `-k`), not whole test files: plan-check
warns `checks-scope` for a pytest check that names a test file without
selecting tests in it, and rejects a stage whose pytest checks leave out
a test its `tests` list writes or turns on, so the gate never passes
a test the stage wrote without running it. It warns `script-tests` when a stage edits a file
whose name a tracked test file mentions and neither the stage's files nor
its checks name that test file: add it to one or the other, so a change
the test notices does not first fail the suite. When the stage deletes
that file or edits it by over 150 lines, it rejects the stage instead
(`script-tests-removed`): such tests break, and a check dropped later to
pass the gate hides the break until the suite runs. It also rejects a
brief that names a path under a `fixtures/` folder that no stage's files
list and the repository lacks (`fixture`): the gate rejects every file
outside the stage's files, so a fixture the builder captures must be
listed in the stage that creates it. With a spec, it warns
`spec-numbers` for a number in the spec's tables or inline code that no
brief's behaviour, tests or done_when holds: pin it in a test (see
[test-planning.md](test-planning.md)). A check on guide or document
text tests that key terms are present or absent, never exact wording.

## out_of_scope
Code or behaviour beside the stage's files that the stage must not change. At most 5.

## load
The facts the stage's needs are computed from (model-selection.md, "The
five dimensions"). Each field is a fact a reviewer can check against the
code; none is an estimate. All six fields are required, empty when nothing
applies.

- `pattern`: the code the change copies, `{"where": "path:line-line",
  "shows": "<what to copy>"}`, or `null` when nothing in the repository is
  near enough to copy. Cite the example, not the file to change; plan-check
  checks the citation.
- `choices`: `algorithm` when the builder picks how a result is computed,
  `data_structure` when it picks how data is held, both, or `[]` when the
  brief settles both.
- `relies_on`: each fact about code outside the stage's files the change
  depends on, `{"where": "path:line-line", "shows": "<the lines>", "fact":
  "<what must stay true>"}`. Cite only code the builder must trust without
  changing it.
- `semantics`: each of `concurrency`, `ordering`, `format`,
  `trust_boundary`, `secrets` and `permissions` the change touches:
  threads or async work; the order of events or writes; a format code or
  a schema reads (JSON, a file another program parses, a wire protocol,
  or the declared key words of a text output a skill names); input from
  outside the program; keys, tokens or passwords; who may do what. Text
  only people or models read is not `format`, even when a test compares
  it exactly.
- `after_run`: `true` when a step depends on what a run shows (run, read
  the result, then act), else `false`.
- `retires`: each code path, option or format the stage removes, `[]` when
  none.

Example, a stage adding login rate limiting:

```
"load": {
  "pattern": {"where": "app/throttle.py:12-40",
              "shows": "a per-key sliding window kept in a dict of deques"},
  "choices": [],
  "relies_on": [{"where": "app/auth.py:30-52",
                 "shows": "authenticate() returns before any response is written",
                 "fact": "a failed attempt is known before the reply is sent"}],
  "semantics": ["trust_boundary"],
  "after_run": false,
  "retires": []
}
```

Its behaviour items carry `"target": "check_rate"` and `"target":
"login"`. Settle an open approach in `provides` and `behaviour` rather
than listing it in `choices`. A brief written before `load` existed holds
the seven old scores instead; it is converted when read (model-selection.md,
"Older briefs").

## session_only
Optional. `true` for a stage that must be built in the session (see
"Session-only stages" in [build-guide.md](../implement-in-phases/build-guide.md)), such as one that must write
outside the repository. Leave it out otherwise.

## allow
Optional. Each entry lets one measured value past the gate's limit for one
place: `where` (`path:function`, `path:<module>` for a module body, or the path for
`file_lines`), `metric` (`statements`, `nesting`, `branches`, `params`,
`returns`, `file_lines` or
`references`), `value`, the most the gate accepts there, `why`, and
`cites` (`where`, `shows`): the contract or external interface that forces
the value, cited like any other code. Write one only when that contract
forces it; otherwise add a stage before this one that refactors the code
with behaviour unchanged. Only planners write `allow`; builders, reviewers
and the reviser never do, and the gate drops no finding without one.
- Good: `{"where": "app/cli.py:main", "metric": "params", "value": 7,
  "why": "the click command takes one parameter per option", "cites":
  {"where": "app/cli.py:12", "shows": "@click.option"}}`
- Bad: an entry whose `why` says the code is fine as it is.

# record

Never written by planning or revising: write `"record": {}` in
`phase.json` and in every stage file. The fields are listed here so that a
reader of a built plan knows them.

- `phase.json`: `start_commit`, the commit the build started from;
  `preexisting`, the paths with edits present before the build or added
  between runs; `runs`, the prepare, revise and review attempts; `findings`, the
  review's findings by `index` with a `status` (`open`, `fixed`, `asked`, `answered`,
  `noted`); `halt`, why the build stopped, or null; `halts`, every halt
  oldest first with its `step`, `stage`, `reason`, `detail`, `raised` time
  and `cleared` time (null until a rerun clears it); `built`, the commit
  that finished the phase, or null. A run's `why` is its outcome line.
- Attempts and runs: `feedback`, the call's process concern from its
  `Process:` line, absent when it reported none.
- Stage file: `revisions`, the hash of the brief at each revision that was
  built; `attempts`, one entry per build attempt with its `revision`, its
  number `n`, whether it was a `fix`, the `tool`, `model` and `effort`,
  the `exit` code, `tokens`, `cost`, `cap`, `tool_calls`, whether it was
  `premium`, its `result` (`accepted`, `failed`, `stopped`, `error`,
  `rejected`, `blocked`) and `why`, for a `blocked` attempt (a check broken
  by an earlier stage) `blamed`, the stage and the full commit SHA, its `checks` (each check's `cmd`, `exit`,
  `seconds` and `tail`, the end of a failing check's output; absent on
  older attempts), its `tests_outside` (the test paths outside the brief a
  fix recorded with `--fix-tests` changed), and its `commit`; `commit`, the
  latest accepted commit of the stage.

Readers ignore unknown fields inside a `record`, so a plan built by an
older or newer driver still loads; a `brief` stays strict.
