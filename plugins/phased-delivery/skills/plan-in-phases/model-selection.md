# Choosing a model and effort

Used by plan-in-phases, which records each stage's load facts in its
brief, and by `run-phase.py`, the driver, which routes every call to a
model and thinking level with `select-models.py route --tool <tool>`, on the
tool chosen as [codex.md](codex.md) describes. The planner records
facts; `pd.rules.load` computes the five dimensions from them, from the
brief's other fields and from the repository at the phase's start commit
(HEAD before the phase starts), and the needs from the dimensions. No
dimension and no need is a judgment: each rule below is one a reviewer can
check against the brief and the code. The facts change only when the brief
is revised (see "Adjust while working").

## The five dimensions

The examples follow one stage: login rate limiting, which creates
`app/ratelimit.py` (30-150 lines) holding `check_rate` and
`tests/test_ratelimit.py` (30-150 lines), edits `app/views/login.py`
(under 30 lines, 120 lines long), and whose context cites
`app/throttle.py:12-40`, the sliding window it copies (`pattern`), and
`app/auth.py:30-52`, which it relies on (`relies_on`). The `load` fields
are in [outline-format.md](../../shared-guidance/outline-format.md) (see "What to settle" there).

### Reasoning: the coding items that hold

Reasoning measures writing difficulty. It is recorded and shown, and sets
no need: routing reads none of it. Count each item that holds, 0 to 2:

1. **no-pattern**: `pattern` is `null` and the stage crosses a boundary:
   its `uses` is not empty, or it works substantively in 2 or more modules
   (see "Concept span"). A stage with no pattern inside one module does
   not count it: a pattern matters where an established standard must be
   followed.
2. **after_run**: `after_run` is `true`.

`choices` counts nowhere. `format`, `trust_boundary` and the relied-on
modules no check covers add to span; three or more behaviour items on one
target and `ordering` or `concurrency` semantics are thinking concerns.

Example: the pattern is cited and `after_run` is false: reasoning 0.

### Thinking: the concerns that hold

A concern is something the builder must re-check its whole change
against. Count each concern that holds, 0 to 5, named in this order:

1. **retires**: `retires` is not empty, or the stage deletes a file.
   `retires` also names each existing contract whose signature the stage
   changes, so a changed signature raises it.
2. **ordering**: `semantics` holds `ordering` or `concurrency`.
3. **security**: `semantics` holds `secrets`, `permissions` or
   `trust_boundary`; any of them is the one concern.
4. **behaviours**: three or more behaviour items share one `target`.
5. **untested**: an edited file that is neither a test nor a doc (`.md`,
   `.rst`, `.txt`) has no test at the base, or a model call wrote the
   brief with `checks` `[]`. Empty checks do not count for a brief the
   driver wrote (`record.brief_by` is `driver`): it is untested only when
   an edited file has no test at the base. A file has no test when no test file has its module's name and no
   test file names the file. A file whose type the repository does not
   test at all does not count: no test file has its suffix or holds the
   suffix as text (`.sh` in a repository whose tests name no shell
   script).

The build call's inputs name the concerns that hold on their `Re-check:`
line.

A test file is one under a `test/` or `tests/` folder, named `test_*`,
`*_test.*`, `*.test.*` or `conftest.py`. Example: no test names
`app/views/login.py` or a module `login` (untested), and `semantics`
holds `trust_boundary` (security): thinking 2.

### Concept span: modules, contracts and span items

Span is the number of modules plus the number of contracts plus the span
items that hold. The modules
are the paths of the brief's substantive files, docs left out: a file it
creates, or edits with `lines` of `30-150` or `over 150`. A deleted file,
an edit `under 30` (a rename, a changed call, an import) and a move (a
file created under the name of a file the brief deletes) are not modules:
they ask little comprehension however many files they span, and what a
deletion risks is a thinking concern. Context citations are not
modules either. A source file is its path without the last extension, and
a test file counts as the source file whose name it tests
(`test_ratelimit.py` counts as `app/ratelimit`), or as its own name when
the brief names no such source file. Equal file names in different folders
are different modules. The contracts are the names in
`provides` and `uses`, each once. The span items:

- **format**: `semantics` holds `format`.
- **trust_boundary**: `semantics` holds `trust_boundary`.
- **relies_on**: 1 per relied-on module no check covers, a module being
  the cited path without its last extension, counted once however many
  `relies_on` citations name it. A check covers a file when it names the
  path or a test file of the same module (`test_auth.py` and
  `auth_test.go` both test `auth`). An outline has no checks yet: its needs
  lines and candidates count every relied-on module, its Pick none.

Example: `app/ratelimit` is created and its test counts as the same
module; the `under 30` edit of `app/views/login.py` is not a module, nor
are the cited files; `provides` names `check_rate` and `RateLimited`;
`semantics` holds `trust_boundary`, and no check names `app/auth.py` or a
test of `auth`: span 5, modules 1.

### Context volume: lines the builder must hold

Context lines are the length at the base of each file the stage edits
that carries load (a deleted file is not held), plus the lines of each range cited in `context`
and `relies_on` in a file outside the stage's files, each range once. A
created file adds nothing. At dispatch the driver also estimates the
call's prompt: the characters of its guide and inputs over 4, in tokens.

Example: `app/views/login.py` is 120 lines and the test file is created;
the cited ranges add 29 and 23 lines: context lines 172.

### Change size: the planned lines

Change lines are the sum over the stage's files, tests included, of the
`lines` bucket's midpoint: 15 for `under 30`, 90 for `30-150`, 200 for
`over 150`. Change size sets the build's token cap, not the model; a
stage that only moves or rewrites tests still needs the tokens to do it.

Example: `app/ratelimit.py` 90, `app/views/login.py` 15 and a created
test file of `30-150` 90: change lines 195.

### Load-free files

A documentation file (`.md`, `.rst`, `.txt`) and a file whose
`comments_only` is `true` carry no load: each counts as no edited file,
no module, no change lines and no held context lines. A stage whose every file is one of these
has all six dimensions at 0, whatever its contracts, load facts and
checks, so its build routes to the cheapest standard row offered; the prompt-size
floor on context still applies.

## Needs

A stage has three needs: comprehension and context, each 0, 1 or 2, and
thinking, 0 to 5; nothing is summed or averaged.

| Need | 0 | 1 | 2 |
| --- | --- | --- | --- |
| comprehension, from span and modules | span under 4 and under 3 modules | span 4 to 9, or 3 or more modules | span 10 or more |
| context, from context lines | under 1000 | 1000 to 2999 | 3000 or more |

Context is at least 1 when the prompt estimate is 35000 tokens or more.
Thinking is the number of concerns that hold.

Example: span 5, modules 1, context lines 172 and the concerns untested
and security give `comprehension:1,context:0,thinking:2`; with a
40000-token prompt, context 1.

`plan-check.py` reports an error for a brief with neither `load` nor the
seven old scores, and for a behaviour item with no `target`. A stage over
the weight budget is split, not given a stronger model: a stage weighs 0.5,
2 or 5 per edited file by its `lines` (half that for a created or deleted
file) and may not pass 12.

## Roles

Every call routes by a role, passed to `route` as `--role`, among the rows of
the tool passed as `--tool`. The rules are the same for either tool. A pick is
a model step and an effort, such as step 1 high; the tool's section of
`models.md` shows its `model effort` name. A row
meets needs when each of its ratings of the three needs is at or above
the matching need; no need is capped.

- **`build`**: stage builds, by the stage's needs: the cheapest standard
  row meeting every need, or the top standard row (the high row of the
  top model step) when none does. The model step follows the concept
  needs: step 2 at comprehension or context 2, step 0 at
  comprehension 0, context 0 and thinking 1 or less, step 1
  otherwise. The effort follows thinking: high at 3 or more, else medium.
  On the shipped table, needs `0,0,1`, `1,0,1`, `1,1,3`, `2,2,2` and
  `2,2,3` (comprehension, context, thinking) give step 0's row,
  step 1 medium, step 1 high, step 2 medium and step 2 high; Codex's step 1 is
  rated for every need, so there the last two give step 1 medium and high, and
  so for each role below that names step 2. A step-0 pick
  takes the tool's fast row while the week has room (below).
  `--up N` steps N times from there, effort first: a medium pick takes
  the same model step's high row, a high pick the next model step's high
  row. Past the top standard row, a second step up takes the premium
  step: the cheapest premium row meeting the needs, else the
  highest-rated one, only when the weekly premium budget has room; else
  the pick stays at the top standard row. `--down N` walks the same
  ladder back: a high pick takes its model step's medium row when that
  is offered, else the previous step's high row; a medium pick takes the
  previous step's high row; the lowest row stays. A pick reached by stepping down is not moved to the
  fast row; the `brief` role, which takes no steps, keeps its pacing.
- **`fix`**: review fixes, routed as a build of the fix's stage. A fix's
  change lines are 15 per `local` finding, plus the stage's change lines
  once when any finding is not `local`.
- **`pass`**: stage, outline and brief reviews and audits, routed as a build with
  comprehension and context needs 1 and thinking 3 (step 1 high).
- **`review`**: the planning reviews of the architecture and the spec: the
  cheapest standard row rated comprehension 2, context 2 and thinking 5
  (step 2 high).
- **`phase-review`**: the phase review: the cheapest standard row meeting
  the highest of each need across the phase's stages, never below the
  `pass` needs, else the top standard row when none does. It never takes a
  premium row.
- **`top`**: the premium reviser:
  the highest-rated premium row when the weekly premium budget has room,
  else the tool's top standard row. The selector reads no plan's budget, so
  the `top` row of `models.md` shows the premium row and names the top
  standard row in its Why; for a tool with no premium row offered it shows
  the top standard row.
- **`prepare`**: the prepare review: the `build` pick for the highest of
  each need across the phase's stages, one `--down` step lower, never
  below the high row of model step 1; `--up` steps from
  there.
- **`brief`**: the brief call of an outline stage, whatever the retry's
  `up` step: the stage's `build` pick when its needs put it at model
  step 0, else step 1's high row; with
  that row not offered, the highest offered row below it, else the lowest
  offered row. phase.md shows each tool's pick on the stage's `Brief:` line.
- **`revise`**: the reviser: the cheapest standard row rated comprehension
  2 and context 2 (step 2 medium), whatever built the stage.
- **`plan`**, **`outline`**: the planning layers' calls, routed as a build:
  `plan` with comprehension and context needs 2 and thinking 3 (step 2 high),
  `outline` with the needs given.
- **`test-writer`**, **`test-reviewer`**: the calls of the phase's test step:
  the cheapest standard row rated 2 in thinking and, in comprehension and
  context, 1 for the writer (step 1 medium) and 2 for the reviewer (step 2
  medium).
- **`curator`**, **`curator-check`**: the edit of a repository's comments and
  documents, and the reading of its diff: the cheapest standard row rated
  comprehension 2, context 2 and thinking 2 (step 2 medium), whatever needs
  or steps are given.
- **`test-curator`**: the judging of a repository's existing tests: the cheapest
  standard row rated comprehension 2, context 2 and thinking 2 (step 2 medium),
  or the highest offered standard row when none meets those ratings.
- **`suite-speeder`** selects the same row as `test-writer` for a suite speed-up.

The driver's calls, flags, exit codes and caps are in "Route each stage" and "Limits" in
[build-guide.md](../implement-in-phases/build-guide.md).

## Weekly premium budget

Premium rows draw on their tool's weekly quota; the shipped table has them for
Claude alone. At most 50% of the week goes
to them; at 1.75 plans a day a plan's share is 50 / 12.25, about 4.1% of
the week, and a phase's share is that divided by its plan's phase count.
Plans are told apart by the plan folder's absolute path. Usage readings
come in whole percent, so each premium call is charged its dollar cost
times a learned weekly percent per dollar times a premium weight (starting
at 0.10 and 1.4); `assess-run.py --fable-rates` relearns both from whole-run
totals. The driver keeps the week's record outside the repository and
starts it over at the weekly reset. A premium call's dollar cap is the
room left; room for less than one useful call ($3.50) counts as none, and
premium rows are then off for the rest of the week unless the user
allows them for one run (see "Limits" in
[build-guide.md](../implement-in-phases/build-guide.md)).

## The models table and the plan's model table

Models, their names and their behavior change often, so this guide names
none. A **row** is one model at one thinking level (effort); the same
model can be strong at one level and weak at another, so rows are
compared as pairs.

The plugin's `models.json` holds one row per pair: the model and effort,
its model `step`, a `fast` flag, a `premium` flag, list prices per million
tokens (`price_in` and `price_out`; a `codex` row also `price_cached_in`,
the price of cached input, and a table whose `codex` row lacks it is
refused), and cost and time relative to the cheapest and fastest row. Each row has three
one-sided ratings, `comprehension` and `context`, 0 to 2, and `thinking`,
the most concerns the row takes; a rating meets every need at or below
it, so a row rated 1 serves needs 0 and 1. The ratings are set by hand from
the source the table's `source` names and its `checked` date; the table
changes only when those are redone.

**Model steps and efforts.** Standard rows carry a model step, dearer and
stronger as it rises; premium rows carry none (`null`) and are reached only
by the `top` role and the premium step. A step holds a row per effort. On the
shipped table each tool has one row at step 0, rated `{0,0,1}`
(comprehension, context, thinking), and a medium and a high row at step 1,
and at step 2, `{2,2,2}` and `{2,2,5}`. Step 1 is rated `{1,1,2}` and
`{1,1,5}` for Claude, and as step 2 for Codex, whose step 2 is dearer, so only
the `top` role and steps up reach it.
A step's high row is its row rated highest in thinking.

**The fast row's weekly switch.** A tool's row flagged `fast` (on the
shipped table Claude's step 1 medium, and none of Codex's) replaces a step-0 pick while the week's usage
leaves room: the weekly percent left must be at least 40 times the part
of the week still to run, so the room asked for falls to 0 at the reset;
with no usage reading the step-0 pick stays. A pick of a build-routed role
reached by stepping down is not moved to the fast row. `models.md` and plan-check
show the unpaced pick.

`scripts/select-models.py` in this plugin (two directories above this
skill's directory) writes the plan's `models.md`: one section per tool of
`models-available.json`, in that file's order and all of the same form. A
section holds the tool's pick for every role, for a role routed by needs at
uniform needs 0, 1 and 2, and every row the tool offers with its step,
ratings, cost and time. Every phase file links to
it. Never write or edit it by hand. Its `Table:` line holds the
fingerprint of `models.json`'s rows. When the plan folder holds
`models-available.json`, plan-check shows each stage's `build` row on
every offered tool in the Pick column, the plan's and each phase's pick mix
and estimated build cost per tool, and warns `load-pattern` for a stage whose `load.pattern` is null
while a `code_read` fact names a pattern.

**Needs lines and candidates.** For each stage above model step 0, plan-check
prints a `needs` line per need above 0, naming the facts behind it:
`01.3: thinking 2 from retires + security`, `01.2: comprehension 1 from
span 5 = 1 modules + 2 provides + trust_boundary + relies_on app/auth`.
A `thinking` line names the concerns that hold in the order above;
`untested` is named last, whether from empty checks or an untested edited
file.
It also finds the one routing candidate, `top-step`, which holds for a stage
with a comprehension or context need of 2.
Candidates and items follow from the needs and from whether the build pick is
above step 0, which equal needs decide alike on either tool, so they are the
same whichever tools the plan folder offers. Only the step number a candidate's
item names can differ: it is that of the first tool in the file.

In a format-3 plan, on a stage above model step 0 that is not done and is in
the checked scope (`--phase`), each candidate that holds needs an
`answers` entry in the outline (`{"candidate", "answer", "reason"}`, the
answer `split`, or `keep` with `reason` one of `one contract`, `atomic
change` or `security boundary`). An unanswered one, or a keep with any other
reason, is `candidate-unanswered`: an error at the
outline gate (`--outline-phase`), and a warning in the full and `--phase`
check, so an outline written by an older plugin passes the check at its
phase start. The outline holds no entry for a fact. When
the driver prepares the stage it lists each declared fact printed in a
needs line as an item, and each candidate that holds again, and the brief
answers each item by its id in `item_answers`. A fact behind a need of 0
is not listed. The declared facts are the span items `format`,
`trust_boundary` and each relied-on module no check covers, and the
concerns `retires` (when `retires` is not empty), `ordering` and
`security`. Modules, contracts, context lines, the concerns `behaviours`
and `untested`, a `retires` raised by a deleted file alone and the other
counts are printed but are not items. An entry naming a candidate that no longer holds is ignored. A
format-2 plan gets the needs lines only.

**Small stages.** A stage is small when every load-carrying file is `under
30`; documentation and comments-only files count nothing. plan-check warns
`small-stage` for a small stage that shares a file, a module or a provided
contract with another stage of its phase: merge it into that stage. It warns
`small-combine` for small stages of one phase with no overlap that fit one
stage within 3 load-carrying files in fewer than 3 modules: combine them.
Both tell modules apart over the files of the compared stages together: a
source file is its path without the extension, a test file is the source it
tests among those files, else its own stem. `pkg_a/__init__.py` and
`pkg_b/__init__.py` are two modules; `pd/load.py` and `tests/test_load.py`
are one. A
scaffold stage is exempt from both, and `layers` does not count a small
stage. Both are warnings in every check.

### 1. List what the session's tool offers

A session, of Claude or Codex, writes its own tool's entry of
`models-available.json` in the plan directory from the tool itself, never
from memory; step 2 adds the other tool's. The file holds `tools`, a list of entries in the format below,
one per tool; a file in the older one-entry shape reads as a one-entry
list. An entry is chosen only when its `tool` equals the requested tool
exactly. The entry is written from: the subagent tool's own parameter description, the
tool's model list or catalog command, or the model list in the session's
instructions. Ignore models the tool marks hidden, legacy or deprecated,
and models the user's account cannot use: ones the user or the project
instructions say are unavailable, or that failed when dispatched. The
format is in the script's header:

- `tool` (`claude-code` or `codex`), `tool_version`, `looked_up_from`;
- `subagent_model_choice`: `allowed`, or `user-only` when the tool lets an
  agent set a subagent's model only if the user asks. Then record
  `opted_in` and `opt_in_where`: routing may pick models only if the user
  or the project instructions (`AGENTS.md`, `CLAUDE.md`) ask for
  phased-delivery model selection. If not opted in, also record
  `session_model`, the model this session runs on; routing then chooses
  only that model's thinking level;
- `models`: each model's `id` as the tool names it and the `efforts` it
  accepts. Add `match` with the table's model name only when the script
  shows a row of that model missing.

### 2. Run the selector

```
python3 scripts/select-models.py available <plan>/models-available.json
python3 scripts/select-models.py <plan>/models-available.json --out <plan>/models.md
```

`available` adds an entry, built from the table's rows, for each tool the
file lacks, so a tool's rows are offered without a session of that tool
listing them. Its `tool_version` is what the tool's `--version` prints (`unknown`
when the tool cannot run or is switched off by `AI_CLAUDE=off` or
`AI_CODEX=off`, which also keeps its command from starting) and its
`looked_up_from` names the table. A tool with no entry offers no row.

A driver that finds no usable row for a tool gives these two commands with
their real paths as its fix, `available` only for a missing entry, since it
keeps existing entries; see "When a tool is out" in [codex.md](codex.md).

What the code enforces, so the agent does not:

- It matches each tool model to a table row by name, at an effort the
  tool lists; a row no tool model names is not offered.
- Only the pairs the table holds are routed; no interpolation.
- An entry offering only premium rows is refused: routing needs a
  standard row.

### 3. Handle what the script reports

- **Exit 0:** done. Read the offered rows; if a model you expected is
  missing, add its `match` and rerun.
- **Exit 2, bad input:** fix the input from what the script printed. A
  premium-only session also exits 2: run the session on a standard model.
- **Exit 3, table missing:** tell the user; the driver cannot route
  without `models.json`.
- **No Python available:** say so in the plan's Notes; plan-check shows no
  picks and the driver cannot run.

At the start of each phase, `run-phase.py` runs

```
python3 scripts/select-models.py check <plan>/models.md
```

which exits 0 when `models.md` is current, 1 when its `Table:` line
differs or is missing, and 3 when the table is missing. On exit 1 the
driver halts `models-stale` with the check's last line. A change to
`models.json`'s rows makes every plan's `models.md` stale at once: `check`
exits 1 and the driver halts `models-stale` for every plan until its
selector is rerun. The Codex rows and `tool` added to `models.json`
cause this once for every plan made earlier. The session then refreshes `models-available.json` from
the tool, reruns the selector, records the change in the phase's Notes and
reruns the driver. Do the same when a dispatch fails because a model is
unavailable. A plan built in a different tool from the one it was planned
in is redone the same way; briefs record facts, not models, so nothing
else changes.

When subagents must inherit the model, still set the row's effort where
the tool allows it, and say in the phase report which needs each stage
had.

## Outline briefs

An outline-only brief (a format-3 plan's stage before its brief layer)
holds no goal, behaviour, checks or context. Its needs read the absent
fields as empty: the untested concern does not hold for want of checks, and with no
checks field every relied-on module counts as covered. The brief call is
routed on these needs.

## Older briefs

A brief written with the seven old scores and no `load` is converted when
read: reasoning is the number of P, J and S scores at 2, thinking is K,
and span, context lines and change lines are computed as for a new brief.
`plan-check.py` reports a warning for it; a revision writes `load` in its
place.

## Fixed choices

- **Reviews** route by role, `review` or `phase-review`. A review exists to catch
  what the author missed, including bad assumptions; it is never routed
  below its role.
- Never dispatch a pair below the one `route` prints without a written
  reason in the phase's Notes; a `--down` retry after a budget stop is
  recorded by its Earlier-Attempt trailer, which `build-check.py commit`
  writes from the stage file's record.

How a call's tool is chosen, when each tool is out, `AI_CLAUDE`, `AI_CODEX`
and `build_tool` are in [codex.md](codex.md).

## Adjust while working

`run-phase.py` steps the ladder after a budget stop or three failed builds (see
"Build each stage" in [build-guide.md](../implement-in-phases/build-guide.md));
the session does not recompute needs or route at dispatch.

- Needs change only when the brief is revised: the reviser updates the
  `load` facts and records why in the Notes, and the driver computes the
  new needs. A builder that stops because the brief is wrong also goes to
  the reviser; a stronger model is not the fix.
- The session answers the halts: `revise-capped` (the reviser left the
  brief unchanged, or the stage was revised too often in one run) and
  `builder-stopped`. Revise the plan, then rerun the driver.
