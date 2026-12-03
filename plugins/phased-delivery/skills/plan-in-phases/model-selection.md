# Choosing a model and effort

Used by plan-in-phases, which records each stage's load facts in its
brief, and by `run-phase.py`, the driver, which routes every call to a
model and thinking level with `select-models.py route`. The planner records
facts; `scripts/load.py` computes the five dimensions from them, from the
brief's other fields and from the repository at the phase's start commit
(HEAD before the phase starts), and the needs from the dimensions. No
dimension and no need is a judgment: each rule below is one a reviewer can
check against the brief and the code. The facts change only when the brief
is revised (see "Adjust while working").

## The five dimensions

The examples follow one stage: login rate limiting, which creates
`app/ratelimit.py` (30-150 lines) holding `check_rate`, edits
`app/views/login.py` (under 30 lines, 120 lines long) and
`tests/test_ratelimit.py` (30-150 lines), and whose context cites
`app/throttle.py:12-40`, the sliding window it copies (`pattern`), and
`app/auth.py:30-52`, which it relies on (`relies_on`). The `load` fields
are in phase-guide.md, "load".

### Reasoning: the reasoning items that hold

Count each item that holds, 0 to 6:

1. `pattern` is `null`: nothing in the repository to copy.
2. `choices` is not empty: the builder picks an algorithm or a data
   structure.
3. Three or more behaviour items name the same `target`.
4. A `relies_on` citation's file is not covered by the checks: no check
   names the path, and no check names a test file of the same module
   (`test_auth.py` and `auth_test.go` both test `auth`).
5. `semantics` holds `concurrency`, `ordering`, `format` or
   `trust_boundary`.
6. `after_run` is `true`.

Example: the pattern is cited, `choices` is empty and the two behaviour
items have different targets, so items 1 to 3 do not hold; no check names
`app/auth.py` or a test of `auth` (item 4) and `semantics` holds
`trust_boundary` (item 5): reasoning 2.

### Thinking: the thinking items that hold

Count each item that holds, 0 to 5:

1. An edited file that is neither a test nor a doc (`.md`, `.rst`, `.txt`)
   has no test at the base: no test file has its module's name and no test
   file names the file.
2. The stage deletes a file, or `retires` is not empty.
3. `semantics` holds `secrets` or `permissions`.
4. The brief has no checks.
5. The brief has five or more behaviour items.

A test file is one under a `test/` or `tests/` folder, named `test_*`,
`*_test.*`, `*.test.*` or `conftest.py`. Example: no test names
`app/views/login.py` or a module `login` (item 1), and nothing else holds:
thinking 1.

### Concept span: modules plus contracts

Span is the number of modules plus the number of contracts. The modules
are the paths of the brief's files and of its context citations, docs left
out: a source file is its path without the last extension, and a test
file counts as the source file whose name it tests (`test_ratelimit.py`
counts as `app/ratelimit`), or as its own name when the brief names no
such source file. The contracts are the names in `provides` and `uses`,
each once.

Example: `app/ratelimit`, `app/views/login`, plus the cited
`app/throttle` and `app/auth` are 4 modules; `provides` names
`check_rate` and `RateLimited`: span 6, modules 4.

### Context volume: lines the builder must hold

Context lines are the length at the base of each file the stage edits or
deletes, docs included, plus the lines of each range cited in `context`
and `relies_on` in a file outside the stage's files, each range once. A
created file adds nothing. At dispatch the driver also estimates the
call's prompt: the characters of its guide and inputs over 4, in tokens.

Example: `app/views/login.py` is 120 lines and the test file is created;
the cited ranges add 29 and 23 lines: context lines 172.

### Change size: the planned lines

Change lines are the sum over the stage's files that are not tests of the
`lines` bucket's midpoint: 15 for `under 30`, 90 for `30-150`, 200 for
`over 150`. Change size sets the build's token cap, not the model.

Example: `app/ratelimit.py` 90 and `app/views/login.py` 15: change lines
105; the test file adds nothing.

## Needs

Each dimension sets a need, 0, 1 or 2 (thinking has no top); nothing is
summed or averaged.

| Need | 0 | 1 | 2 |
| --- | --- | --- | --- |
| coding, from reasoning | 0 items | 1 item | 2 or more |
| comprehension, from span | under 4 | 4 to 6 | 7 or more, or 4 or more modules |
| context, from context lines | under 1000 | 1000 to 2999 | 3000 or more |

Context is at least 1 when the prompt estimate is 20000 tokens or more.
Thinking is the thinking-item count.

Example: reasoning 2, modules 4, context lines 172 and thinking 1 give
`coding:2,comprehension:2,context:0,thinking:1`; with a 24000-token prompt,
context 1.

`plan-check.py` reports an error for a brief with neither `load` nor the
seven old scores, and for a behaviour item with no `target`. A stage over
the weight budget is split, not given a stronger model (phase-guide.md,
"Budget").

## Roles

Every call routes by one of four roles, passed to `route` as `--role`:

- **`build`**: stage builds and review fixes, by the stage's needs. A
  fix's needs are its stage's; its change lines are 15 per `local`
  finding, plus the stage's change lines once when any finding is not
  `local`.
- **`pass`**: the targeted passes and the audit: every need 1, no
  thinking step.
- **`review`**: the prepare, revise and phase reviews: the cheapest
  standard candidate with intelligence level 2.
- **`top`**: the premium reviser, and the review of a phase holding a stage
  with all three needs at 2, or coding 2 with two or more thinking items:
  the best intelligence rank within the pick ceiling, a premium candidate
  when the weekly premium budget has room, else the best standard
  candidate.

How `build` picks:

- A candidate qualifies when its coding, comprehension and context levels
  each meet the matching need. A level of `null` (no value) meets no need.
- **Lightest-stage rule:** a candidate below coding level 1 qualifies only
  when every need and the thinking count are 0. A failed try there steps to
  the cheapest candidate with a higher coding level.
- Among qualifying standard candidates none dominates (another as high on
  every level and no dearer), it takes the lowest expected cost, its own
  cost plus a failure rate times the cost of the next candidate up, within
  1.5 times the fastest expected time. Premium candidates are never
  dropped as dominated: the trigger and the budget hold them back.
- One or more thinking items take the same model one thinking level up,
  when that level qualifies. **Thinking is capped at `high`** for every
  candidate and every role; a premium model is picked at `medium` at most.
- A retry steps up to the cheapest candidate with a higher coding level;
  past the last standard one, a second step up takes the cheapest premium
  candidate with a better coding rank, only when the premium budget has
  room.
- When no candidate qualifies, it takes the standard candidate with the
  highest levels on the unmet needs and says so in `why`.

The driver's calls, flags, exit codes and caps are in "Route each stage"
and "Limits" in [build-guide.md](../implement-in-phases/build-guide.md).

## Weekly premium budget

Premium candidates draw on the weekly quota. At most 50% of the week goes
to them; at 1.75 plans a day a plan's share is 50 / 12.25, about 4.1% of
the week, and a phase's share is that divided by its plan's phase count.
Plans are told apart by the plan folder's absolute path. Usage readings
come in whole percent, so each premium call is charged its dollar cost
times a learned weekly percent per dollar times a premium weight (starting
at 0.10 and 1.4); `assess-run.py --observed` relearns both from whole-run
totals. The driver keeps the week's record outside the repository and
starts it over at the weekly reset. A premium call's dollar cap is the
room left; room for less than one useful call ($3.50) counts as none, and
premium candidates are then off for the rest of the week unless the user
allows them for one run (see "Limits" in
[build-guide.md](../implement-in-phases/build-guide.md)).

## The routing table and the plan's model table

Models, their names, their thinking levels and their behavior change
often, so this guide names none. A **candidate** is one model at one
thinking level (effort); the same model can be strong at one level and
weak at another, so candidates are compared as pairs.

The plugin's `routing-table.json`, rebuilt weekly by
`scripts/routing-table.py` and committed only when it changes, holds per
candidate its identity, a premium flag, list prices, output speed, cost and
time relative to the cheapest and fastest candidates, coding and
intelligence ranks, and a level from -1 to 2 for each property:

- **coding**: the highest level whose floor the candidate's FrontierCode
  score meets, as a fraction of the best score at `high` or below; floors
  0.41, 0.67 and 0.78;
- **intelligence**: likewise from the intelligence index; floors 0.48,
  0.78 and 0.83;
- -1 is below every floor; `null` is no value.

Comprehension and context handling use the intelligence level until an
observed level replaces it. `assess-run.py --observed` computes observed
levels from every plan under a plans folder, for each candidate with at
least 15 first builds, and writes them to
`${XDG_CONFIG_HOME:-~/.config}/phased-delivery/assessments/observed-levels.json`,
outside any repository; the selector and `route` read it when present.

`scripts/select-models.py` in this plugin (two directories above this
skill's directory) writes the plan's `models.md`: the picks of each role
and of builds at uniform needs 0, 1 and 2, every candidate with its levels,
cost and time, and every exclusion with its reason. Every phase file links
to it. Never write or edit it by hand. Its `Table:` line holds the table's
fingerprint and a hash of the observed levels.

### 1. List what the running tool offers

Write `models-available.json` in the plan directory from the tool itself,
never from memory: the subagent tool's own parameter description, the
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
  reports a name it could not match.

### 2. Run the selector

```
python3 scripts/select-models.py <plan>/models-available.json --out <plan>/models.md
```

What the code enforces, so the agent does not:

- It matches each tool model to a table model by name; a short name
  resolves to the newest version of that one family, and anything
  ambiguous is excluded with a reason.
- Only thinking levels the table holds become candidates; no
  interpolation. Levels above `high`, and above a premium model's pick
  ceiling, are never routed.
- A candidate with no relative cost or time is never routed; one with no
  coding or intelligence level is not routed to a role that needs it.

### 3. Handle what the script reports

- **Exit 0:** done. Read the Matches and Excluded lists; if a model you
  expected is excluded for a name mismatch, add its `match` and rerun.
- **Exit 3, table missing:** fall back by hand and say so in `models.md`:
  rank models by the tool's own descriptions, the fastest and cheapest for
  builds whose needs are all 0, a general-purpose model for other builds
  and passes, the most capable for `review` and `top`, and thinking `low`,
  `medium` or `high` by the highest need, never above `high`.
- **Exit 4, nothing selectable, or exit 2, bad input:** fix the input from
  what the script printed; if nothing is selectable, use the fallback.
- **No Python available:** use the fallback.

At the start of each phase, `run-phase.py` runs

```
python3 scripts/select-models.py check <plan>/models.md
```

which exits 0 when `models.md` is current, 1 when its `Table:` line
differs or is missing, and 3 when the table is missing. On exit 1 the
driver halts `models-stale` with the check's last line. A change to the
routing table, or an `assess-run.py --observed` run that changes the
observed levels, makes every plan's `models.md` stale at once: `check`
exits 1 and the driver halts `models-stale` for every plan until its
selector is rerun. The session then refreshes `models-available.json` from the tool, reruns the selector,
records the change in the phase's Notes and reruns the driver. Do the same
when a dispatch fails because a model is unavailable. When the routing
table is missing, tell the user: the driver cannot route without it, so
the phase waits until it exists. A plan built in a different tool from the
one it was planned in is redone the same way; briefs record facts, not
models, so nothing else changes.

When subagents must inherit the model, still set the candidate's effort
where the tool allows it, and say in the phase report which needs each
stage had.

## Older briefs

A brief written with the seven old scores and no `load` is converted when
read: reasoning is the number of P, J and S scores at 2, thinking is K,
and span, context lines and change lines are computed as for a new brief.
`plan-check.py` reports a warning for it; a revision writes `load` in its
place.

## Fixed choices

- **Reviews** route by role, `review` or `top` (on
  `models-available-codex.json` when the routing rule in
  [codex.md](codex.md) sends the review to Codex). A review exists to catch
  what the author missed, including bad assumptions; it is never routed
  below its role.
- Never dispatch a pair below the one `route` prints without a written
  reason in the phase's Notes; a `--down` retry after a budget stop is
  recorded by its Earlier-Attempt trailer, which `build-check.py commit`
  writes from the stage file's record.

Codex builders, Codex availability and the Codex routing rule are in
[codex.md](codex.md).

## Adjust while working

`run-phase.py` steps the ladder after a stopped or failed build (see
"Build each stage" in [build-guide.md](../implement-in-phases/build-guide.md));
the session does not recompute needs or route at dispatch.

- Needs change only when the brief is revised: the reviser updates the
  `load` facts and records why in the Notes, and the driver computes the
  new needs. A builder that stops because the brief is wrong also goes to
  the reviser; a stronger model is not the fix.
- The session answers the halts: `revise-capped` (the reviser left the
  brief unchanged, or the stage was revised too often in one run) and
  `builder-stopped`. Revise the plan, then rerun the driver.
