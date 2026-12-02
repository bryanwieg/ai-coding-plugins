# Choosing a model and effort

Used by plan-in-phases, which scores every stage and records a tier and
effort, and by `run-phase.py`, the driver, which routes each stage to a
model and thinking level with `select-models.py route` from the scores its
brief holds when it dispatches a builder. Scores change only when the brief
is revised (see "Adjust while working"). Score from the brief and the code as read now, not
from how much work the task looks like, from memory or from habit.

## Score the task

Score each measure 0, 1 or 2 using the observable criteria. When a measure
sits between two scores, take the higher. If you cannot score a measure
without guessing, you have not read enough: read the code, then score.

| Measure | 0 | 1 | 2 |
| --- | --- | --- | --- |
| **J: Judgment left** | The brief names a near-identical example and every change follows it; the agent only writes it out | The agent chooses local details no other code sees: private helper names, loop structure | The agent chooses an approach, algorithm or data structure, or anything other code will see |
| **R: Files to read** to change it safely (callers, callees, contracts, tests) | 3 or fewer | 4–10 | More than 10, spread across more than one component, or a data set that cannot be read whole |
| **C: Contracts** | Uses only settled contracts, unchanged | Implements a signature or format the plan already defines | Defines or changes a contract another stage or component uses |
| **K: Risk items** (count from the list below) | None | One | Two or more |
| **P: Pattern to follow** | A near-identical example exists; the brief names the file | Similar code exists but needs adapting | Nothing comparable in the repository |
| **V: Verification** of "Done when" | Fully by running tests, a build or the program | Partly by running, partly by reading | Only by reading code |
| **S: Sequencing** of the changes | Independent edits; no step depends on another's result | Ordered steps, but none depends on what a run shows | A step depends on what a run shows (run, look at the result, then act) |

Risk items for K: a trust boundary; security, authentication, permissions or
secrets; concurrency, async ordering or shared mutable state; persisted data,
file or wire formats, or migration; deleting data or retiring a code path;
touched code with no tests covering it.

plan-check.py reports a score error for a stage not yet built that is below
one of these minimums, which its stage file shows:

- C at least 2 when another stage of the plan names a contract it provides in
  its uses.
- V at least 2 when it has no checks.
- R at least 1 when its files and code citations name more than 3 distinct
  paths, and at least 2 when they name more than 10.
- K at least 1 when it deletes a file or a test.

## Pick the tier

Add the scores (0–14), then apply the overrides in order. Plans record the
tier, not a model name, so a plan written in one tool can be built in
another. Tiers stay in plans as a summary: the driver routes each stage
from its seven scores (see "Route each stage" in
[build-guide.md](../implement-in-phases/build-guide.md)).

| Total | Tier |
| --- | --- |
| 0–3 | `small` |
| 4–8 | `middle` |
| 9–14 | `top` |

A single measure at 2 does not make a stage `top`: only a total of 9 or
more does. (Changed 2026-11-24: the old override, any of J, C or K at 2
means `top`, sent 39% of stages to the most expensive pair.) A measure at 2
raises `middle` to `middle+` (override 2).

`top` has a step above it for the highest scores: **`top+`** is a
`top` stage with a total of 12 or more, or with K = 2 (`plan-check.py`'s
`hardest`). Only `top+` stages, and the reviews of phases that hold one,
get the most capable pair (Fable low today); other `top` stages get the
frontier pair one below it (Opus high), and a failed build there steps
up with `--up`. (Changed 2026-11-24: `top` on the most capable pair sent
every review and every total of 9 to Fable high, at about twice Fable
medium's run cost. Changed 2026-11-26: Fable still took 148 of 258 scored
stages, mostly Fable low on `middle+`, at $1.59 a stage against $0.35 to
$0.61 for Opus high; its benchmark run cost understates its real spend.)

Overrides, which always win over the total:

1. **`small` only for mechanical stages:** J, K and S all 0, C at most 1
   (it may implement a signature the plan already defines), P = 0 (the
   brief names a near-identical example) and V = 0 (every "Done when" item
   is a command). Otherwise use at least `middle`, whatever the total. The
   cheapest candidates do well at writing out a precise change and poorly
   at following dependent steps, noticing what the brief leaves unsaid, or
   accounting accurately for their own actions; `small` work must need none
   of those, and its builder's report is never taken as evidence (see
   implement-in-phases).
2. **`middle` with any measure at 2: use `middle+`**, the next more capable
   candidate above the `middle` pick in `models.md`. With K = 0 and that
   single 2 the only one, the driver still starts it like a `middle` stage
   with K = 0, at `medium` thinking (Opus medium), and a failed build steps
   up from there; a 2 on S or R keeps its `high` cap and the usual pick.
   (Changed 2026-12-02: Opus high cost about twice Opus medium on such
   stages with no better results.)

## Choose the model and thinking level: the plan's model table

Models, their names, their thinking levels and their behavior change often,
so this guide names none. A tier maps to a **candidate**: one model at one
thinking level (effort). The same model can be strong at one level and poor
at another, so candidates are compared as pairs, never as models alone.

The mapping is computed by code, not judged by reading tables:
`scripts/select-models.py` in this plugin (two directories above this
skill's directory) reads the plugin's `model-profiles.json` and writes the
plan's `models.md`, the per-tier summary; its `route` subcommand picks each
stage's pair at dispatch. Every phase file links to `models.md`. Never
write or edit it by hand.

The profiles hold one entry per model and thinking level, from the
Artificial Analysis data: scores, benchmark run cost, prices, speed, a
premium or standard price class (premium: output price of $30 or more per
million tokens) and the points gained and cost multiplied by each step up
in thinking level. A weekly workflow rebuilds them only when the model list
or a price changes; a change to scores alone is ignored. The selector uses
them at any age and writes their fingerprint into `models.md` as a
`Profiles:` line.

### 1. List what the running tool offers

Write `models-available.json` in the plan directory from the tool itself,
never from memory: the subagent tool's own parameter description, the tool's
model list or catalog command, or the model list in the session's
instructions. Ignore models the tool marks hidden, legacy or deprecated, and
models the user's account cannot use: ones the user or the project
instructions say are unavailable, or that failed when dispatched. The
format is in the script's header:

- `tool` (`claude-code` or `codex`), `tool_version`, `looked_up_from`;
- `subagent_model_choice`: `allowed`, or `user-only` when the tool lets an
  agent set a subagent's model only if the user asks. Then record `opted_in`
  and `opt_in_where`: tiers may pick models only if the user or the project
  instructions (`AGENTS.md`, `CLAUDE.md`) ask for phased-delivery model
  selection. If not opted in, also record `session_model`, the model this
  session runs on; tiers then choose only that model's thinking level;
- `models`: each model's `id` as the tool names it and the `efforts` it
  accepts. Add `match` with the report's model name only when the script
  reports a name it could not match.

### 2. Run the selector

```
python3 scripts/select-models.py <plan>/models-available.json --out <plan>/models.md
```

What the code enforces, so the agent does not:

- It matches each tool model to a report model by name; a short name such as
  `opus` resolves to the newest version of that one family, and anything
  ambiguous is excluded with a reason.
- **Only thinking levels the report benchmarked** become candidates; offered
  levels without a benchmark row are excluded. No interpolation.
- **Thinking-level ceilings:** Codex models never run above `max`; Claude
  models never above `high`, except Haiku, which may use `xhigh`. Higher
  levels, and levels the script cannot place, are denied even if offered
  and charted. The ceilings are the `CEILINGS` table in the script.
- **Pick ceilings:** Fable is never picked above `medium`. Its higher
  levels still set the best score the floors are measured from, so the
  other tiers keep their picks (`PICK_CEILINGS`).
- Each candidate is scored by the Artificial Analysis Intelligence Index
  (a quarter coding, plus reasoning-heavy science and HLE-Diamond; the free
  data has no separate coding or reasoning score) and costed by the benchmark run cost, which counts
  the tokens a thinking level spends, not only the price per token.
- Each tier takes the **cheapest candidate scoring close enough to the
  best** (the floors are constants at the top of the script). So a more capable
  model at low thinking beats a less capable model at high thinking when it scores
  as well for less. `middle+` is the next more capable candidate above
  `middle`. Below `top` only standard-price candidates are picked. `top+`
  takes the floor of 97% of the best score; `top` is the frontier pair one
  below `top+`'s, or `middle+`'s pick when that scores more. A tier no
  candidate meets takes the best-scoring one, then the 3-point tie rule.
- **Within 3 points, the cheaper candidate wins.** After a tier picks, any
  cheaper candidate scoring within 3 index points of the pick replaces it,
  even across a floor (for `middle+`, only candidates still above
  `middle`).

`models.md` lists the inputs, every match, every candidate with score and
cost, and every exclusion with its reason, so a reviewer can check it or
rerun the script.

### 3. Handle what the script reports

- **Exit 0:** done. Read the Matches and Excluded lists; if a model you
  expected is excluded for a name mismatch, add its `match` and rerun.
- **Exit 3, profiles missing:** fall back by hand and say
  so in `models.md`: rank models by the tool's own descriptions (fastest and
  cheapest to `small`, general-purpose to `middle`, most capable to `top`)
  and use effort low, medium and high for the three tiers, never above the
  thinking-level ceilings.
- **Exit 4, nothing selectable, or exit 2, bad input:** fix the input from
  what the script printed; if nothing is selectable, use the fallback.
- **No Python available:** use the fallback.

At the start of each phase, `run-phase.py` runs

```
python3 scripts/select-models.py check <plan>/models.md
```

and goes on when `models.md` is current. Otherwise it halts `models-stale`
with the check's last line. The session then refreshes as this guide says:
when the Profiles line differs or is missing, refresh
`models-available.json` from the tool, rerun the selector, record the
change in the phase's Notes and rerun the driver. Do the same when a
dispatch fails because a model is unavailable. When the model profiles
are missing, tell the user: the driver cannot route without profiles, so
the phase waits until they exist. A plan built in a different tool from the one it was
planned in is redone the same way; briefs record tiers and scores, so
nothing else changes.

When subagents must inherit the model, still set the candidate's effort
where the tool allows it, and say in the phase report which tier each stage
called for.

## Record the score

Write the scores in each stage brief's `Model basis` line, for example
`J1 R1 C1 K0 P0 V1 S0 = 4 -> middle`, and name any override applied.
Reviewers check the scores against the code. Scores change only when the
brief is revised; the driver routes from them (see "Adjust while working").

## Examples

- Register a new command in an existing dispatch table, following the
  neighboring entry the brief names, and add one test: J0 R0 C0 K0 P0 V0
  S0 = 0 -> `small`.
- Change a function, run its tests, expect one named test to fail, then
  update that test: J0 R0 C0 K0 P0 V0 S2 = 2 -> override 1 -> `middle`
  -> override 2 -> `middle+`.
- Fill in the body of a planned parser function against a defined signature,
  reading a config file another tool writes, with tests: J1 R1 C1 K1 P1 V0
  S0 = 5 -> `middle`.
- Same parser, but the input format must be inferred from samples and the
  brief leaves the error-handling approach open: J2 R1 C1 K1 P1 V0 S0
  = 6 -> override 2 -> `middle+`. Better still, the planner should settle
  the approach and re-score.
- Replace the session store with a new one, migrating stored sessions and
  retiring the old path: J1 R2 C2 K2 P2 V1 S1 = 11 -> `top+`.

Size is not scored: it picks no model but limits a stage's weight,
through the stage weight budget (phase-guide.md, "Budget"). A stage over
the budget is split, not given a bigger model.

## Fixed choices

- **Reviews run on `top`** through `route --review` (on
  `models-available-codex.json` when the routing rule in
  [codex.md](codex.md) sends the review to Codex), or on `top+` when the phase holds a `top+` stage. A review exists
  to catch what the author missed, including bad assumptions; it never runs
  below `top`, but the most capable pair on every review is more than most
  phases need. Its cost counts against the premium budget, but it never
  drops a step.
- **Planning and plan revision** use `top`; a plan review uses `top+` when
  the plan holds a `top+` stage.
- Never dispatch a pair below the one `route` prints for the stage's scores
  without a written reason in the phase's Notes; a `--down` retry after a
  budget stop is recorded by its Earlier-Attempt trailer, which
  `build-check.py commit` writes from the stage file's record.

Codex builders, Codex availability and the Codex routing rule are in
[codex.md](codex.md).

## Adjust while working

`run-phase.py` steps the ladder after a stopped or failed build (see
"Build each stage" in [build-guide.md](../implement-in-phases/build-guide.md));
the session does not re-score or route at dispatch.

- A score changes only when the brief is revised: the reviser updates
  `Model basis` and records why in the Notes, and `route` reads the new
  scores. A builder that stops because the brief is wrong also goes to the
  reviser; a higher tier is not the fix.
- The session answers the halts: `revise-capped` (the reviser left the
  brief unchanged, or the stage was revised too often in one run) and
  `builder-stopped`. Revise the plan, then rerun the driver.
