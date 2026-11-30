# Choosing a model and effort

Used by plan-in-phases, which scores every stage and records a tier and
effort, and by `run-phase.py`, the driver, which routes each stage to a
model and thinking level with `select-models.py route` from the scores its
brief holds when it dispatches a builder. Scores change only when the brief
is revised (see "Adjust while working"). Score from the brief and the code as read now, not
from how small the task looks, from memory or from habit.

## Score the task

Score each measure 0, 1 or 2 using the observable criteria. When a measure
sits between two scores, take the higher. If you cannot score a measure
without guessing, you have not read enough: read the code, then score.

| Measure | 0 | 1 | 2 |
| --- | --- | --- | --- |
| **J: Judgment left** | The brief names a near-identical example and every change follows it; the agent only writes it out | The agent chooses local details no other code sees: private helper names, loop structure | The agent chooses an approach, algorithm or data structure, or anything other code will see |
| **R: Files to read** to change it safely (callers, callees, contracts, tests) | 3 or fewer | 4–10 | More than 10, spread across more than one component, or a data set too large to read whole |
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
another. Tiers stay in plans as a summary: at dispatch, `route` picks the
stage's pair from its seven scores (see "Route each stage").

| Total | Tier |
| --- | --- |
| 0–3 | `small` |
| 4–8 | `middle` |
| 9–14 | `top` |

A single measure at 2 does not make a stage `top`: only a total of 9 or
more does. (Changed 2026-11-24: the old override, any of J, C or K at 2
means `top`, sent 39% of stages to the most expensive pair.) A measure at 2
raises `middle` to `middle+` (override 2).

`top` has a step above it for the most extreme complexity: **`top+`** is a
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
   candidate above the `middle` pick in `models.md`.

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
  best** (the floors are constants at the top of the script). So a large
  model at low thinking beats a small model at high thinking when it scores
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

## Route each stage

The driver, `scripts/run-phase.py`, is the one that routes: before every
stage build, fix, revision and the phase review it runs

```
python3 scripts/select-models.py route <plan>/models-available.json --scores J1R1C1K0P0V1S0 [--down N | --up N] [--premium-spent USD] [--review]
```

`--scores` is the stage's `model_basis` scores as its brief holds them,
written without spaces. The session routes nothing itself; the driver,
version 1, routes to Claude only, as if Codex were off. It prints one JSON line: `model`, `effort`, `tier`,
`premium`, `score`, `cap_tokens`, `cap_usd` and `why` (the rules that
shaped the pick). Exit codes: 0 printed; 2 bad input (fix it from the
message); 3 profiles missing; 4 no selectable pair. The driver halts
`build-error` on any exit but 0, with route's message; it never falls back
to a pair of its own, which would get around the premium budget and the
cap.

What `route` does, in this order:

| Rule | Pick |
| --- | --- |
| Candidates | Offered pairs within the thinking-level ceilings that have a score and a benchmark run cost, minus low-gain thinking steps: a step up gaining under 2 points for more than 1.5 times the run cost of the level below. The best score is taken here; then pairs above their pick ceiling (Fable above `medium`) are left out. |
| Frontier | Only pairs on the score/cost frontier: a pair another beats on both score and cost is never chosen. |
| Tier | The tier from the scores with the overrides above, and `top+` for the hardest `top` stages; `--review` uses `top`, or `top+` when its scores are a `top+` stage's. The pick is the cheapest frontier pair meeting the tier's floor, then any cheaper pair within 3 points; `middle+` is the next frontier pair above the `middle` pick; `top` is the frontier pair one below the `top+` pick, never below `middle+`'s standard pick. |
| Premium budget | With `--premium-spent` at or above $10, builds leave premium pairs out. |
| Mechanical (J, P and V all 0, tier above `small`) | Thinking at `medium` or below. `small` stages keep the small model's higher levels. |
| Long or wide (S or R = 2, tier above `small`) | Thinking at `high` or below. |
| Plain `middle` (K = 0, not mechanical) | Starts at the best standard pair at `medium` thinking or below, when that costs no more than the pick; `--up` and `--down` step from there on the full frontier, so a failed build retries a level up (Opus medium, then Opus high). |
| Risk (K of 1 or more) | One frontier pair up, below `top` only: K = 2 makes a `top` stage `top+`. |
| Design or contract (J = 2 or C = 2) | Among pairs meeting the floor that score at least the pick and cost at most 1.5 times it, the lowest thinking level: a larger model at lower thinking. This and the speed preference never move a standard pick onto a premium pair. |
| Long or wide (S or R = 2, tier above `small`) | Among pairs meeting the floor within 3 points of the pick (with K of 1 or more, at least the risk step's score) and costing at most 1.5 times it, the fastest, if at least 1.2 times the pick's speed (thinking levels of one model differ by a few percent). |
| Premium below `top` | A premium pick below `top` (and `top+`) is routed again without premium pairs, and the standard pick is taken: a premium pair's benchmark run cost understates its real spend. Only a `--up` retry after a failed build, when the standard pairs run out before the step, takes the cheapest pair scoring above the standard pick (the next model up at low thinking, not more thinking on a smaller model). |
| `--down N`, `--up N` | Move N frontier pairs cheaper or dearer from the pick, stopping at either end. N is 0 or more; not both at once. |
| `--review` | `top`, or `top+` when `--scores` are a `top+` stage's (the driver passes the phase's hardest stage); premium spend and the scores' other signals do not shape it (no caps, risk step or preferences). |

The constants (`LOW_GAIN_POINTS`, `LOW_GAIN_COST_RATIO`, `FLOORS`,
`TIE_POINTS`, `PICK_CEILINGS`, `PREMIUM_BUDGET_USD`, `PREFER_COST_RATIO`, `SPEED_GAIN`, `CAP_TOKENS`) are
at the top of the script.

### Limits

- **Stage caps:** `cap_tokens` is 150000 for `small`, 400000 for `middle`
  and `middle+`, 1000000 for `top` and `top+`. `cap_usd` is that many tokens at the
  pair's input price, rounded to cents, and never below $0.25
  (`MIN_CAP_USD`): at the input price alone a `small` stage on Haiku would
  get $0.01, below one headless run. `claude-build.sh` stops the build
  there. A paid calibration run is still to set the caps.
- **Budget stop:** the first build of a stage's revision that
  `claude-build.sh` stops at its cap (exit 8) runs the reviser, which may
  split an `internals` stage. Unchanged, the stage is retried one step down
  the frontier; revised, the new revision is built. Later budget stops of
  that revision step down without the reviser (see "Adjust while
  working").
- **Premium budget, $10 per phase:** the driver records each
  `claude-build.sh` run of a pair `route` printed with `"premium": true`,
  and every phase review, with `build-check.py record ...
  --premium`, and passes `build-check.py spend <phase dir>` (the runs'
  `Cost:`, or `cap_usd` when the cost is `unknown`) to `route` as
  `--premium-spent`. Once it reaches $10, builds get no premium pair for
  the rest of the phase.
- **Reviews** use `route --review`: `top`, or `top+` for a phase with a
  `top+` stage, their cost counted
  against the premium budget when built by `claude-build.sh`, never a step
  down. A review stopped at its
  cap is reported to the user, not retried lower.
- **Codex runs** add nothing to the premium spend and their `route` calls
  pass no `--premium-spent`: Codex runs on its own quota.
- **Codex builds** have no cap: `codex exec` has no budget option, and
  Codex runs on its own quota (see "Builders in another tool").

### claude-build.sh

Claude stages and reviews are built headless, so a runaway is stopped, not
just counted:

```
scripts/claude-build.sh REPO PROMPT MODEL EFFORT BUDGET_USD OUTDIR [GUIDE]
```

PROMPT is a file outside REPO holding the call's inputs; its text is passed
to `claude -p`. GUIDE is the fixed guide, stage-builder.md (or
phase-reviewer.md), passed with `--append-system-prompt-file`, where the
prompt cache keeps it across calls; `--exclude-dynamic-system-prompt-sections`
is always passed so that prefix stays the same. With no GUIDE, PROMPT holds
the guide too. The driver passes GUIDE and keeps `prompt.md`, guide and
inputs together, in the call's folder for reading. Claude works in REPO with the phased-delivery plugin off and
`--max-budget-usd BUDGET_USD`. MODEL, EFFORT and BUDGET_USD are route's
`model`, `effort` and `cap_usd`. OUTDIR receives `report.md` (the final
message), `stream.jsonl`, `stderr.txt`, `live.log` (`tail -f` it to watch
the call), `progress.log` (one line per event), `commands/NN.log` (each
command's output, capped by `CLAUDE_BUILD_LOG_CAP`, default 50 MB) and,
when the call stalls, `stall.md`; every file is kept. It prints
`Tokens: N` and `Cost: X.XX` (each `unknown` when claude reports none).
Exit: 0 built; 2 usage; 7 stalled while the model worked or a command ran
(`CLAUDE_BUILD_STALL`, default 300 s); 10 stalled while a background task
was listed (`CLAUDE_BUILD_TASK_STALL`, default 1800 s) or on the call's
third hung command (a hung command alone is stopped with exit 124); 8 the
budget was reached; other non-zero: claude's exit status. Never commits.
See build-guide.md's "When a call stalls"
([build-guide.md](../implement-in-phases/build-guide.md)).

`CLAUDE_BUILD_PERMISSIONS` sets the permission mode. Unset:
`acceptEdits`, so file edits work and commands follow the project's own
allow rules (a command they do not allow cannot run). `bypassPermissions`:
only for a session already in a sandbox container (the ai-coding sandbox
sets it already). Any other value exits 2.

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

Size is not scored: it picks no model but limits how big a stage may be,
through the stage weight budget (phase-guide.md, "Budget"). A stage over
the budget is split, not given a bigger model.

## Fixed choices

- **Reviews run on `top`** through `route --review` (on
  `models-available-codex.json` when the routing rule sends the review to
  Codex), or on `top+` when the phase holds a `top+` stage. A review exists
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

## Builders in another tool

When the session is not Codex and Codex is on (see below), stages may be
built there with `scripts/codex-build.sh`. Codex runs on its own plan, so
this spares the session's quota, and Codex models follow a brief closely
when it is narrow. How much goes to Codex depends on both tools' usage.

### Codex availability

Codex is **off** for the rest of the day when any of these holds, and
**on** otherwise. `codex-usage.py` caches the answer for the local day in
`codex-availability.json` (beside `claude-usage.json`), so it runs `codex`
at most once a day; while the cache says off it exits 3 at once with
`Codex is off today: <cause>`. Off never prompts the user; after fixing
the cause, the user runs `codex-usage.py --recheck`.

| Cause | Detected by | Action |
| --- | --- | --- |
| `AI_CODEX=off` in the environment | `codex-usage.py` exit 3 | off while it is set (read every time, never cached); unset `AI_CODEX` to use Codex |
| `codex` not installed | `codex-usage.py` exit 3 | off for the day (cached) |
| found off earlier today | `codex-usage.py` exit 3 (`Codex is off today: ...`) | off for the day |
| not signed in | `codex-usage.py` exit 4 | off for the day (cached), no prompt; tell the user to sign in (`! codex login --device-auth`) and run `codex-usage.py --recheck` |
| availability check timed out | `codex-usage.py` exit 5 | off for this check only, never room; nothing is cached and the next check runs again |
| Codex cannot be used (expired subscription, account error) | `codex-build.sh` exit 6 | off for the day: run `codex-usage.py --record-off "<cause>"` |
| Codex's sandbox cannot start here | `codex-build.sh` exit 5 | off for the day: run `codex-usage.py --record-off "<cause>"`; tell the user to set `CODEX_BUILD_SANDBOX=danger-full-access` only if the session already runs in a sandbox container (the ai-coding sandbox sets it already) |
| sign-in lapsed during a build | `codex-build.sh` exit 3 | off for the day, no prompt: run `codex-usage.py --record-off "sign-in lapsed; run codex logout && codex login --device-auth"`; tell the user to sign in again and run `codex-usage.py --recheck` |

- **A Codex dispatch runs alone:** no other stage is built in the same
  checkout while it runs; stages marked parallel run one after another
  when one of them goes to Codex.
- **A failed Codex build** (exit 3, 5, 6 or 7) leaves no accepted work.
  Before each Codex dispatch, snapshot the checkout passed as REPO:
  every path `git status --porcelain --untracked-files=all` lists (both
  sides of a rename), with its `git hash-object` or `absent` when the file
  does not exist. On failure, before anything else, compare with the
  paths listed now: a path listed now but not in the snapshot is Codex's;
  restore it to `HEAD` (`git restore --source=HEAD --staged --worktree`),
  or delete it when `HEAD` lacks it. A path in the snapshot whose hash or
  `absent` state now differs: stop and ask the user instead of restoring
  it.
- **After a failed build** (exit 3, 5, 6 or 7), the stage is built by the
  routing rule as if Codex had no room; exits 3, 5 and 6 also record
  Codex off for the day as in the table.
- **Exit 7, Codex out of quota during a build**, is not "off": it is "no
  room" for this dispatch (see the routing rule).
- **When:** a session told at start that Codex is off today (exit 3 or
  4) treats it as off without checking again. Otherwise run
  `codex-usage.py` before a phase's first dispatch, ahead of refreshing
  `models-available-codex.json` and `models-codex.md`; it answers from
  the daily cache. When that check times out (exit 5), the phase starts
  without Codex and its Notes record `Codex check timed out`, not off;
  exit 5 at a check before a dispatch builds that stage in the session. Only when the plan has `models-codex.md` and the
  session is not Codex.
- **Off means not loaded:** no refresh of the Codex model files, no usage
  scripts, no routing table, nothing routed to Codex; the phase runs as it
  would without Codex. Record `Codex off today: <cause and the script's
  line>` in the phase's Notes and in the phase report.
- **Day scope:** off lasts the local day, in every session, until
  `codex-usage.py --recheck` finds Codex usable; the next day checks
  again. The Notes line is history, not a switch.
- **No quota is not "off":** it stays the per-dispatch "no room" in the
  routing rule (from `codex-usage.py` exit 1 or `codex-build.sh` exit 7),
  because Codex's windows reset within hours.
- `AI_CODEX` is the user's switch, shared with the ai-coding sandbox:
  `off` turns Codex off; unset or any other value leaves it to detection.
- **Plan time:** when the session is not Codex and Codex is on by the
  table above, also write `models-available-codex.json` (`tool`: `codex`, models and efforts from
  `codex debug models`, `subagent_model_choice`: `allowed`, since
  `codex-build.sh` sets the model) and generate `models-codex.md` from it
  with the selector. All tier rules and ceilings apply unchanged. When
  Codex is off, write neither.

### The routing rule

Codex is off in driver version 1: `run-phase.py` routes every stage and
the review to Claude. This rule is kept as reference for when Codex
returns. Only while Codex is on. Checked before **every** stage dispatch and before
the phase review. Run `scripts/claude-usage.py` (Claude level) and
`scripts/codex-usage.py` (exit 0 or 2 means room; exit 1 means no room;
exit 3, 4 or 5 is handled by the availability table first). No usage data
(exit 2: Codex has not run yet) counts as room, since a build that does
hit the limit reports exit 7.

| Claude level (exit) | Codex has room | Codex has no room |
| --- | --- | --- |
| on pace (0) or no data (3) | narrow stages (weight 2 or less, R = 0) to Codex | build in session |
| ahead of pace (1) | stages with weight 4 or less and R <= 1 to Codex | build in session |
| nearly out (2) | every build stage **and** the phase review to Codex | decided when Codex returns |

Width caps what goes to Codex until Claude is nearly out, because Codex
models lose track across many files and large amounts of data; only when
the session cannot continue does sparing its quota outweigh that.

- A stage goes to Codex only when `models-codex.md` has a candidate for
  its tier; otherwise it is built in the session.
- Codex builds use the pair `route` prints for
  `models-available-codex.json`, with no cap; a Codex review uses
  `route --review` on it, through `scripts/codex-build.sh` with
  phase-reviewer.md as the prompt file.
- **Session-only stages** (those that must write outside the repository;
  their brief sets `session_only`) are built in the session at every
  level, including level 2; the rule never sends them to Codex. The driver
  halts at one for the session to build, and `build-check.py record`
  refuses a session build of any other stage.
- Planning, plan revision, plan-review rounds and the orchestrator's own
  work stay in the session at every level; only stage builds and the phase
  review are routed (`codex-build.sh` can write only the repository and
  /tmp, hence the session-only stages above).
- Without `models-codex.md` (no Codex at plan time), none of this
  applies: every stage and the review are built in the session.
- When the level changes during a phase, record it in the phase's Notes
  with both scripts' output lines.

## Adjust while working

`run-phase.py` steps the ladder; the session does not re-score or route at
dispatch.

- The driver routes each stage from its brief's `Model basis`. A score
  changes only when the brief is revised: the reviser updates `Model basis`
  and records why in the Notes, and `route` reads the new scores.
- The driver counts a stage's attempts per revision of its brief. The
  first build of a revision that `claude-build.sh` stops at its cap (exit
  8) goes to the reviser first; when the reviser leaves the brief
  unchanged, and after later stopped builds, it routes the next with
  `route --down N`, N the stopped attempts. After builds that
  failed their checks or that the driver rejected (the build edited the
  plan, or its commit failed), it routes with `route --up N`, N those
  failures. A review finding does not step the ladder: its fix is built at
  the stage's routed pair, and a failed fix halts `fix-failed`. Where the
  model is inherited, `route` moves only its thinking level.
- The ladder is used up when one revision has both stopped and failed
  attempts (never net `--down` against `--up`), or when `route` lands on a
  pair already tried. The driver then calls the reviser, which revises the
  brief, re-scoring a measure that was under-scored, or leaves it
  unchanged. A builder that stops because the brief is wrong also goes to
  the reviser; a higher tier is not the fix.
- The session answers the halts: `revise-capped` (the reviser left the
  brief unchanged, or the stage was revised too often in one run) and
  `builder-stopped`. Revise the plan, then rerun the driver.
