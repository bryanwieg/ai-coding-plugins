# AI coding plugins

Personal plugins for coding agents, for Claude Code and Codex.

## Layout

```
.claude-plugin/marketplace.json     Marketplace: lists every plugin
plugins/<plugin>/
  .claude-plugin/plugin.json        Plugin manifest
  skills/<skill>/SKILL.md           Agent skills
  hooks/hooks.json                  Optional hooks, with their scripts
```

Each plugin directory is self-contained. Codex reads the same
`.claude-plugin` marketplace and manifests, so one copy serves both tools; a
separate `.codex-plugin/plugin.json` is only needed if a plugin must differ
in Codex.

## Plugins

| Plugin | Skills |
| --- | --- |
| `phased-delivery` | `plan-in-phases`, `implement-in-phases`, `assess-delivery`, `audit-practice` |

### Automatic use of phased-delivery

The agent picks the skills on its own from their descriptions, and the
plugin's hooks encourage it further:

- **SessionStart** tells the agent to run plan-in-phases' estimate before the
  first edit of a change that touches more than one file, and lists
  unfinished phase files in the repository (found by the "Implement with the
  implement-in-phases skill" line every phase file carries).
- **UserPromptSubmit** adds a one-line reminder when a prompt asks to plan,
  build or change something (planning, phases, migrating, rewriting,
  refactoring, implementing, adding, building, creating, changing, updating,
  extending, replacing, supporting, integrating, features). The skill's capped
  estimate sends small changes back to direct work. It is silent otherwise,
  for example on questions and plain fixes.

- **PreToolUse** on `Bash` refuses a `git commit` that adds more test cases
  than the branch may add (see New test cases). It acts in every repository
  of a session with the plugin enabled.

That makes three hooks. The two reminders are POSIX `sh` with only `git`,
`grep`, `sed` and `awk`; no `jq` or other install is needed. The commit hook
runs `scripts/case-gate.py hook` with `python3`. In a repository with `.py`
files it also needs pytest for that Python, or `PHASED_DELIVERY_PYTEST`: an
absolute path or a name on PATH, plus arguments. It refuses the commit when
collection fails. Collection runs the repository's conftest and test modules
with the caller's environment.

Claude Code runs the hooks once the plugin is enabled; for Codex see
[Codex](#codex). The commit hook was tried in a session of each:

- Claude Code (with `--plugin-dir`): verified; a commit with three new cases
  was refused and `HEAD` was unchanged.
- Codex: not verified; the installed copy of the plugin did not hold the hook.

Both skills can
also be run directly as `/plan-in-phases` and `/implement-in-phases`.

To make phased delivery the rule in a particular project, add to its
`CLAUDE.md` (Claude Code) or `AGENTS.md` (Codex):

```
Plan any change that touches several files, a shared contract or the
architecture with the plan-in-phases skill before writing code, and build
phased plans only with the implement-in-phases skill.
```

### Models

The skills never name models. Each stage's brief records its load, and the
router reads its needs from it: `span` (the modules it works in, files it
creates or edits by 30 lines or more, plus the contracts it touches, plus the
`format`, `trust_boundary` and `relies_on` items), `context lines` (the lines
of the files it edits and cites), `thinking` (the concerns that hold) and
`change lines` (the midpoints of its files' line bands). Files that are
documentation or marked `comments_only` add no load, and a stage whose every
file is one has every load dimension at 0 (a prompt of 20,000 tokens or more
still sets context to 1). Size never raises the model: change lines set the
build's token cap. There are three needs. Comprehension is 2 from a span of 10
(so opus), 1 from a span of 4 or from 3 modules, else 0; context is 0 under
1,000 lines, 1 under 3,000 and 2 from 3,000, and at least 1 for a prompt of
20,000 tokens or more; thinking is the count of five named concerns that hold:
`retires` (a deletion or retired contract), `ordering`, `security`,
`behaviours` (three or more behaviour items on one target) and `untested`
(an edited non-test file with no test at the phase's start, or empty checks in
a brief a model call wrote; empty checks do not count for a brief the driver
wrote), with no cap for a stage of short files. A build
call's inputs carry a `- Re-check:` line naming the concerns held at the
phase's start commit, and no line when none holds. A brief that holds the old
seven scores in `model_basis` and no `load` is converted when read. A Claude session lists its offered models and efforts in `models-available.json`
then runs `select-models.py available`; any other session runs that command
alone. It creates the file if needed and adds missing tool entries while
keeping existing entries. `select-models.py` writes `models.md` from it and
`models.json`, with one `## <tool>` section per entry of
`models-available.json`, in that file's order.

`plugins/phased-delivery/models.json` is the routing table, kept by hand, in
format 3: each row names its tool (`claude-code` or `codex`), model and effort.
Claude rows are haiku high, sonnet medium and high,
opus medium and high, and fable low and medium. Codex has five non-premium,
non-fast rows: gpt-6.2-sol low, medium and high (steps 0, 1, 1), and
gpt-6.3-astra medium and high (step 2). Its step 1 is rated for every need, so
only the `top` role and steps up reach its step 2. Each row holds its model step (none for premium), its effort, three one-sided
ratings (`comprehension`, `context`, `thinking`, the most concerns the row
takes; a rating meets every need at or below it), its cost and time relative
to the cheapest and fastest row, its list prices per million tokens (a Codex
row also `price_cached_in`, the price of cached input) and a
premium flag. Cost
and time come from the Artificial Analysis cost and time per task; the ratings
are ours. A row is offered when its tool's entry in `models-available.json` names
its model and effort. The file has one entry per tool; the old single-entry
shape is also accepted. `route` requires
`--tool claude-code|codex`, and exits 2 without it or when
`models-available.json` has no entry for that tool. The selector writes the table's fingerprint
into `models.md` as its `Table:` line; at the start of each phase the
implementer runs `select-models.py check` and reruns the selector only when
the table changed. The format change altered the fingerprint, so existing
`models.md` files need the models step rerun. The scripts use only the Python standard library and run
the `pd` package.

Claude standard rows carry a model step, dearer and stronger as it rises: step 0
(haiku), step 1 (sonnet) and step 2 (opus); premium rows (fable) carry none.
A model's rows differ in effort, medium or high. The ladder moves effort
first: a medium row steps up to its model's high row, and a high row to the
next step's high row; a step down goes back the same way. Haiku high stays.
At each dispatch, `select-models.py route --role ROLE --needs ...` picks one row
the tool offers:

- `build` (a stage's build and its fixes) takes the cheapest standard row
  meeting every need, or the top standard row when none does. `--up N` and
  `--down N` move that many ladder steps; a second step up
  past the tool's top standard row (opus high on Claude)
  takes the cheapest premium row meeting the needs, when the weekly premium
  budget has room.
- `review` (the phase review) takes the cheapest standard row rated
  comprehension 2, context 2 and thinking 5 (opus high on Claude); `pass` (the
  structure pass and the audit) routes as a build at needs of 1, 1 and 3 on
  comprehension, context and thinking.
- `top` (the premium reviser and the review of a phase with a demanding stage,
  one with comprehension or context 2 and thinking 3 or more)
  takes the highest-rated premium row while the premium budget has room, else
  the tool's top standard row. The `top` row of `models.md` shows the premium
  row and names the top standard row in its Why, as the selector reads no
  plan's budget.
- `test-writer` (the phase's test writer) and `test-reviewer` (its reviewer)
  take the cheapest standard row rated thinking 2 and, in comprehension and
  context, 1 for the writer (sonnet medium on Claude) and 2 for the reviewer
  (opus medium).
- `plan` (the plan layer's call) routes as a build at needs 2, 2, 3, and
  `outline` (a phase's outline call) as a build at that phase's needs, its
  thinking need 0 under 500 planned change lines, 1 from 500 to 1499 and 3 from
  1500, which is a high-effort row; the
  table's `plan_pair` and `outline_pair` in `build.json` pin their rows. Their
  calls have a 1M token cap.
- `prepare` (the phase prepare review) takes the build pick for the highest of
  each need across the phase's stages one ladder step down, never below
  step 1's high row (sonnet high on Claude); `brief` (a stage's brief call, see Planning by layers) takes the build
  pick on that stage's own needs when it is at step 0, else step 1's high
  row (sonnet high on Claude);
  `revise` takes the cheapest standard row rated comprehension 2
  and context 2, whatever built the stage.

A step-0 pick takes the fast row (sonnet medium) while the week's usage leaves
room, else haiku high: the weekly percent left, from the newest usage reading
(the newest of `claude -p /usage`, the status line's `claude-usage.json` and
a recent call's rate-limit event),
must be at least 40 times the part of the week still to run, so the room asked
for falls to 0 at the reset. With no reading it takes the cheap row. The fast row follows Claude's week
and Claude's readings; Codex has no fast row.
A pick reached by stepping down (`--down` above `--up`) is not moved to the fast row.

`plan-check` writes a Pick column in each phase file's stage table, a `Picks:`
line with the phase's picks (model and effort, with stage counts) and estimated
build cost, a `needs` line per need above 0 on each stage above step 0 naming
the load behind it (a `thinking` line names its concerns), and the routing
candidate that holds: `top-step`, for a stage whose build is at the top standard
step (comprehension or context 2). A brief call's input lists
`k`, `t`, `c` and `r` items under `- Items:`, and its gate checks one typed
answer per id in `item_answers`: `item-unanswered`, `item-repeated`,
`item-unknown` (quoting the listed ids), `item-verdict`, `item-command` and
`item-file` each quote the item id. A `top-step` candidate is answered `split`
or `keep` with one of three reasons: `one contract`, `atomic change` or
`security boundary`; a keep with any other reason leaves the candidate
unanswered. `candidate-unanswered` is an
error at the outline gate and a warning elsewhere, for a candidate with no
`answers` entry.
The item problems of a stage whose stored items hold a retired rule name, one
an older plugin listed and the current plugin no longer produces, are warnings,
not errors.
A stage file in the old format, with `kept` entries holding `fact`, gets an
`old-format` error that says to rerun the outline or prepare.
It warns `load-pattern`
for a stage whose `load.pattern` is null while a `code_read` fact names a
pattern. A stage's comprehension
counts the modules it changes, not the ones it only cites. Reports speak of
picks: the planning report prints `Picks as planned`, the assessment
`Picks as built` and `First-try failures by brief writer's pick`, and `models.md` has a
`Step` column. Picks as built include Codex model rows.

Each Claude call has a dollar cap: its token cap at the pair's input price, and at
least $0.25. A build's token cap is 15 tokens per prompt token times 1 plus its
change lines over 50, between 150k and 1.5M; a pass's is 400k, and a review's
or the top pair's is 1M. A Codex call has no dollar cap; its cost is its own
tokens at the row's list prices, cached input at `price_cached_in`. Codex
reports a thread's running totals, so a call that resumes or forks a session
counts what it added to those of the step it continues, and its usage is
`unknown` when those cannot be subtracted. Every `claude -p` and `codex exec` runs with `PYTHONDONTWRITEBYTECODE=1`, overriding an inherited value. No call can start a subagent: Claude's tool list has none, and a new Codex thread gets `--no-subagents`. The driver runs calls headless through `pd`
as `claude -p` or `codex exec` according to the pair's tool (build-guide.md, "Model calls"). The first
budget stop of a stage's revision runs the reviser, which may split an
`internals` stage; an unchanged brief, or a later stop of the same revision,
is retried on the next cheaper ladder step (`--down 1`). A stage that fails its checks
is tried three times on one pick, then one ladder step up; the count carries over a revised brief. A review
fix takes three tries a step in the same way, except for a size kind, which ends at the second failure. A review fix whose fixer stops is not retried up: its
findings go to the reviser in round 1 and are noted in round 2. The caps and
cutoffs are not yet calibrated.

Claude premium rows (fable) draw on a weekly budget. Fable drains the whole week's
usage fast, so before each call the driver reads the plan's meters from
`claude -p /usage` (run without `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`,
read again every 5 minutes), which count Fable used anywhere: other sessions
and other tools too. With `AI_CLAUDE=off` `claude -p /usage` is not run. Fable runs only while the whole week is on pace: its
percent used at most 5 points over the share of the week elapsed. It is off
once the Fable week itself is 50% used. Without a `/usage` reading the pace
comes from the status line or the build streams, and with none at all only
the shares below apply. A plan gets 4.1% of the week (50% over 12.25 plans a
week), split across its phases, and a phase's room is the least of what is
left of the plan's share, of the plugin's 50% of the week and of the pace
room. A premium call's cap is that room at the learned rate, and is 0 (Fable
off) below $3.50. Each premium call's dollar
cost times that rate is added to the week's record, `fable-week.json` under
`$XDG_CONFIG_HOME/phased-delivery` (`~/.config` when unset). When Fable is
off, `run-phase.py` routes no premium call and says why in its feed;
`--allow-fable` lifts the check for one run.

The builder may edit files and runs only the commands your project's
permission rules allow; set `CLAUDE_BUILD_PERMISSIONS=bypassPermissions` only
when Claude Code already runs in a sandbox container (the ai-coding sandbox
image sets it). `CODEX_BUILD_SANDBOX` selects `workspace-write` (the
default) or `danger-full-access` for each Codex call; another value exits 2.
Under `workspace-write` a Codex call without edit tools runs read-only.

Each call's folder holds `live.log` (`tail -f` it to watch the call as it
runs), `progress.log` (one line per event) and `commands/` (each command's
output). Codex folders also hold `codex-events.jsonl`, `schema.json` when
typed, and `unavailable.json` when refused (exit 9), with the reason
(`model-refused` for a model the account does not offer). Both tools use the same
stall limits and exits. A call that makes no progress is stopped: after `CLAUDE_BUILD_STALL`
seconds (default 300 s) while the model works, 600 s more while a command
runs, or after `CLAUDE_BUILD_TASK_STALL` seconds (default 1800 s) while a
background task is listed. A stopped call keeps `stall.md`, which says what
stalled and what to check; [build-guide.md](plugins/phased-delivery/skills/implement-in-phases/build-guide.md)
"When a call stalls" has the states and exits. Claude builders run with every
installed plugin off, except those named in
`CLAUDE_BUILD_PLUGINS` (comma- or space-separated `name@marketplace`), which
keep their `settings.json` setting; phased-delivery itself is always off.
Before a call, its tool is [chosen](#choosing-the-tool) from both tools'
readings. A tool with a window at 95 percent is out until that window's reset,
a refused call moves to the other tool, and the run waits only when both are
out. Each Claude call also gets only the built-in tools Bash, Read, Edit and Write (planning and read-only review calls get Read, Grep and Glob),
no MCP servers, and no skills or slash commands, which saves about 20k tokens
of setup on every turn.
Every call's system prompt is its agent's one guide followed by the
shared-guidance files `AGENTS` (`pd/data/agents.py`) declares for that agent.
`reading.md` is declared for every agent and tells it to read the code around a
line a search found before citing or relying on it.

### Planning mode

plan-in-phases starts with a quick estimate that decides how much planning a
change gets: **direct** (no plan; the change is made in context), **quick**
(one work phase plus the final docs phase, checked by the script, no review
subagent) or **full**. The
agent first sketches the parts from the request alone; `plugins/phased-delivery/scripts/plan-mode.py`
searches for the users of what changes and prints the lowest and highest
score the sketch allows, and when both give the same mode the estimate
stops there, before any file is read. Otherwise the agent lists up to 5
terms, the script finds the files that mention them, the agent reads at most 5 and fills a
form, and the script searches for the users of what changes and scores
kind × size × reach per part. Documentation files (READMEs, changelogs,
anything under `docs/`) never count as reach. A quick plan is re-scored from
its `plan.json`, leaving out the docs phase, and can move up to full or down
to direct.

### Planning by layers

`plugins/phased-delivery/scripts/run-plan.py PLAN_DIR --spec SPEC` plans the
whole change as a driver, each model call a headless `claude -p` or
`codex exec` on the [chosen tool](#choosing-the-tool), whose system
prompt is its layer's guide plus the shared-guidance files declared for it: the
plan and architecture calls get `plan-format.md`, the outline and outline-review
calls `outline-format.md`, and all of them `reading.md`. It has three layers: the plan layer writes
`plan.json`; the outline layer writes each phase's `phase.json` and
outline-only stage files; the brief layer writes full stage briefs. Each
layer is gated by `plan-check.py` (the `--plan-only` gate after the plan, the
`--outline-phase` gate after each phase's outline). A full plan also gets an
architecture review of the plan with its revise, and an outline review of each
phase; `--size quick` makes no review calls, tells the plan and outline calls
the quick limits (one work phase of at most 3 stages) and gates them. The
driver writes the run's size into `plan.json`, so a `--size full` rerun after
a rescore is checked, and assessed, as full. A phase whose own `plan.json`
entries (its phase entry, a decision or an outcome of its slice) changed after
its outline was accepted, as when that rerun's architecture revise changes
them, is outlined again before its review. In a full plan, an outline accepted after the last accepted outline review is reviewed again; a revise run or reviewer check does not trigger another review. Briefs are not written by
run-plan.py: `run-phase.py` writes each outline stage's full brief at prepare. Every brief of a phase is written before its first stage is built, so a brief call gets a `Not built yet` line for each strictly earlier uncommitted stage, naming the files it writes and the contracts it provides that this stage uses.
A small stage gets a brief written by the driver, with no call; when plan-check
rejects it, the stage returns to its outline and gets the brief call (the
`driver_briefs` setting turns this off). A prepare or revise call that
changes a driver-written brief removes its driver mark; an unchanged brief
keeps it. Every other stage gets one call, and the driver checks the phase clean before building it. Each plan,
outline and brief call takes a draft step, then an items step in the same
session that answers the readers, routing candidates or items the draft raised;
a draft with none skips the items step. The plan
call lists a reader item for each test file importing a phase's files and takes
`reader_answers`: an `affected` file is added to the phase's `files`, and
plan.json stores `readers`. Prepare lists no reader items: it keeps the
`kept`, `check` and `candidate` items. A brief
may not change the outline's title, kind, order, files, provides, uses or
tests (the locked fields); a stage file that already holds a full
brief gets no brief call. Each layer gets three tries; a try that fails its
gate, gives no usable output or changes a file in the repository or plan folder (undone,
recorded as rejected with the paths) is retried by resuming the failed session
with the problems, on the same model and effort; while that session's tool is
out, a new session on the other tool gets the full input instead. A retry that creates new
items is followed by an items step. The third failed try is followed by one
step-up try, a new session one model step up (the top standard row takes the
premium row when the Fable share has room, else the same pick), and a failed
step-up try halts naming both picks. The step-up prints a labelled `step-up`
warning line in the feed, and its session is the one later re-entries resume. A
brief retry may return `item_answers` alone when every problem names an item:
the driver keeps the brief that failed (`failed-brief.json` in the gated call's
folder) and replaces those answers in it by id, with no second draft.
The items step, and a retry that keeps a brief, list with each load-fact item
that names a file the `checks` commands covering that file (`covered_by`),
computed by the driver, so the writer copies a command instead of judging
coverage.
A re-entry of a layer within 50 minutes of that layer session's last step
resumes the session while its tool is not out, given a `Changed` input that lists only the entries and
documents that changed since; after 50 minutes, or with the transcript missing,
the call starts a new session with the full input, and with the session's tool
out it starts one on the other tool. Each finding of a review has
an id (`AR1`, `OR02-1`). The revise after a review answers every now finding as
`changed` or `disputed`, and the driver gates the answers by script (a missing
answer, a `changed` entry that did not change, a `disputed` answer without
`path:line`, or a listed repository file that no try of the revise's session
opened since the review fails it). Credit requires a completed, successful Read
or supported shell read: `cat`, `nl`, `sed`, `head`, `tail`, `rg`, `grep` or
`git grep` with supported options. For example, `cat -- FILE`, `head -c 2 FILE`,
`rg PATTERN FILE` and `nl -ba FILE | sed -n '1,80p'` count; `echo FILE`,
a failed or skipped read and an unfinished command do not. Shell credit is
limited to a reader after literal `cd` commands or a supported numbered
pipeline; unsupported options and unsettled expansions earn none. `sed -n`
credits supported line ranges and counts across its input files, stopping at
an uncreditable input. `git grep` credits only tracked regular files, and paths
outside the repository cannot earn credit. A
passing revise is judged by the reviewer check, a step of the review's session,
which gives each answer a verdict and may add new now findings. A `not resolved`
or `upheld` verdict, or a new finding, gives a fresh revise (a new session with
its own tries and step-up try) and one more check; a second failure halts
`plan-failed` or `outline-failed`. A revise for `plan` findings, or of a review
stored before ids, takes no answers and no check. The formats are in
`shared-guidance/revise-answers.md`.

For Codex planning calls, the denied-path check rejects the call after a command
has run if it named a denied path or printed a line beginning with one. This
cannot take back what was seen and is not filesystem isolation. It resolves symlinks, literal
`cd` chains, shell wrappers and unquoted globs; quoted wildcards remain literal.
It checks command words and output rather than proving a file was opened, and
cannot follow a working directory supplied separately from the command because
Codex events do not report it. Other unseen forms are listed in
[What a call may not read](plugins/phased-delivery/skills/plan-in-phases/codex.md#what-a-call-may-not-read).
This check is separate from revise read credit.

Of the Claude calls, plan, outline, architecture and outline-review calls run with
`CLAUDE_CODE_PROMPT_CACHE_TTL=1h` and every other one with 5m, an exported
value winning: their re-entries come minutes apart, and resumed sessions would
otherwise re-write the cache.

Every Claude call of a run uses the run's own `claude-config` folder, removed when the
run ends and swept if a run crashed (a refreshed credentials file is copied
back), so no session appears in the user's `claude --resume` list. The layers'
last sessions are kept under `<plan dir>/runs/sessions` after a halt or a
`--size quick` exit 0 (removed after a full exit 0, and when older than an hour
at the next start) and copied into the next run's config.

`planning.json` records every call (layer, role, tool, pair, step, session, tokens,
cost, result): each run is a draft, items, retry or check step, a draft or retry handed
to an items step is recorded `drafted`, and each step records its own cost and tokens. A call refused by its tool is
recorded as `moved`. Runs also hold `revise`, `answers`, `verdicts`, `findings` with ids,
`stepped_from`, `failed` and `seen` where they apply. It also records the halts and the boundary rejections, `dropped` (`{phase, name, at}`: a
plan.json contract the whole-plan check reports as an `internal` problem, which the driver deletes
from plan.json itself, without a model call), and `readers` with the `plan`
hit rate `{total, affected}`. The accepted brief's
`record.items` keep each item's answer with its model and effort. `run-plan.py --report` prints the
planning report from it without planning, and `assess-run.py` prints its
Planning calls section; both print, after the call lines, a revise line per
revise after a review (session author or fresh and why, counts of `changed` and
`disputed` answers, each answer's id, type and verdict, whether a fresh revise
ran, cache read and written; a revise that failed its gate shows `gate failed`
with its problem count and no verdict) and a step-up line per step-up try. The report has a `Driver briefs: N of M` line, the
stages with a full brief that the driver wrote and whose driver mark is still
on. The driver exits 0 when planned, 10 when halted (read
the halt in `planning.json`; a planner that asks questions writes
`questions.json` with options and a recommendation, and the rerun resumes the
asking layer's session within 50 minutes, or starts a new one from the files on
disk) and 2 for bad usage.

### Plan checks

plan-in-phases writes the plan as JSON and keeps it for the plan's whole
life: `plan.json` (outcomes, cross-phase decisions, a contract registry,
outcome tests, phases) and, per phase, a folder `NN-name` holding
`phase.json` and one stage file `NN.n.json` per stage. Each of those has a
`brief`, written by the layers (outline at planning, the full brief at prepare) and by revising, and a `record`, written only by
the build scripts. The plan and outline field rules are in the shared-guidance files
`plan-format.md` and `outline-format.md`, and the brief's in `layer-brief.md`,
down to the interface level and no further. Each phase is a self-contained
piece of the goal that declares in `depends_on` the earlier phases whose
contracts its stages use. Inside a phase, each stage has a `kind` naming its
level: `skeleton`, `interfaces`, `internals`, `tests`, `integration`, built in that
order (adjacent levels may merge, such as `skeleton+interfaces`, but `tests` is
never joined with `+`); a quick plan's stages may come in any order. A plan has a
`tests` stage only when the spec or design names tests as a deliverable; it lists
test files only and is never in the docs phase. `plugins/phased-delivery/scripts/plan-check.py` (also the layer gate: `--plan-only` checks
`plan.json` alone and `--outline-phase NN` one phase's outline; see Planning by
layers) checks what needs no
judgment (each contract listed by its provider and users, each phase's
`depends_on` against the contracts its stages use, build order, the stage
kind order in a full plan, one final docs phase that updates the
documentation the change made stale, files, the load
of each stage, spec and design quotes, code
citations, found by their shows words with line numbers as hints, no code
in briefs). Builders write no tests, except in a `tests` stage: every other
stage's `tests` list is `[]`, no check asks for a test per outcome, and the
stage gate fails a build or fix of such a stage whose change adds a test
case (see New test cases). A non-empty `tests` list in a stage file
not yet committed is a plan-check error of kind `tests` at the stage's id
(message: builders write no tests, so `tests` must be `[]`), unless the stage
is of kind `tests`, which lists its tests there; a committed stage's list is
history and passes. A `tests` stage's attempt may add test cases to test
files and fails the gate with `changes non-test files: <paths>` for any
non-test path it changes. Three plan-check errors concern it, at the stage's id
and the same in quick plans: `tests-file` (a listed file is not a test file),
`tests-order` (it is ordered at or after an integration stage of its phase) and
`tests-phase` (it is in the docs phase). The phase's other
tests come from the test step after the stages (see The phase driver). It also warns, never failing a run: `script-tests` for a
tracked test file that names a file the stage edits but is in none of the
stage's files, its checks and its `unrun_tests` (a test acknowledged as naming another file or as unable to run on the gate host), and `spec-numbers` for a number in the spec
that no brief's behaviour, tests or done-when pins. It renders `plan.md`
and each phase folder's `phase.md` for reading; `plan.md` lists the
independent phases, pairs with no `depends_on` path between them and no file
in common. The rendered files are never edited. The architecture and outline reviewers report only a closed list of finding types, each marked `now` (fixed before another round) or `build` (left in the phase's notes for the prepare run), and each naming the `files` its fix edits. An outline review finding that names a file no phase of `plan.json` lists goes to a plan revise instead, gated on listing the file, and then to the outline of the phase that now lists it; never to notes. A finding whose only unlisted paths are inside the plan folder keeps its `when` and is not work for a plan revise; a path in a sibling folder still goes to a plan revise. An outline that needs a file its phase does not list returns a file request (`files_request`, each with the path, its `action`, its `lines` and why), not a question: the driver lists each requested path in that phase's files in `plan.json` itself, with no model call, and calls that phase's outline again on the same pick, with no halt and no `questions.json`; outlines of other phases are not written again. Only when the plan with the added files fails its own check does the request go to a plan revise, gated on a phase listing each requested path. The requests count among the outline's tries, ending in `outline-failed`, or in `plan-failed` when the revise fails its gate. The `interfaces-first` rule is also checked at a phase's own outline gate: a stage providing a contract that a file of a later phase uses, in another module, needs a skeleton or interfaces level, before the later phase is outlined.
A work phase not yet built whose two or more stages with internals share work (one uses a contract another
stage of the phase provides, or two list one file) and do not open with a
`skeleton`, `interfaces` or `skeleton+interfaces` stage is an error (`layers`); a
small stage is not counted. A stage other than that scaffold stage, not yet built, whose load-carrying
files are all under 30 lines and that shares a file, a module or a contract with
another stage of its phase (two files are the same module by their paths
without the extension, a test file being the source it tests among the compared
stages' files, so equal file names in different folders are different modules)
is a `small-stage` warning; two or more such stages
that overlap nothing are a `small-combine` warning, grouped within three
load-carrying files in fewer than 3 modules. A work phase estimated
under 150 non-test lines in a plan with other work phases is a `small-phase`
error: each phase pays its own prepare and review. A stage check naming a
non-test file that a later stage of its phase edits is a `check-later`
warning: fixes rerun every check after the later stages. The measurer skips
data and document files for duplicates, names no candidate for a last word
three files of a directory share (`main`, `*_of`), and never reports a
function or class the stage provides as unreferenced. `build.json`'s
`reference` globs name files the measurer never compares against for
duplicates and candidates, such as the old code a rewrite keeps beside the
new. A stage may import the files of an earlier stage that provides a
contract it uses, as it may an `existing` one. Each driver call's folder holds
`inputs.json`: the call's metadata (label, kind, stage, model, effort, commit
and start), its items, each with a name, a source and its text, and their
sizes. `inputs.md` is rendered from it: a builder's brief, the contracts it
uses, the decisions for its phase, the phase's notes and handoffs, and the code
it edits or cites. A builder's `context.md` holds
every decision, every phase's notes and every handoff under a numbered table
of contents, and `inputs.md` names it. Every call ends with structured output
checked against the schema of its kind and kept as `report.json`, with
`report.md` rendered from it; a call that exits 0 without it halts as a
`build-error` naming `report.json`. It uses only the Python standard library.

### Build checks

implement-in-phases builds from the same files. Revising a phase edits its
stage files and raises the `revision` of each changed brief, and
`plugins/phased-delivery/scripts/build-check.py` does the bookkeeping from
a phase folder: it gates each build with the stage file's files and check
commands, refuses a model and thinking level already tried for the stage at
its current revision (a brief changed without a higher revision is an
error), lets the session build only a stage marked `session_only`, prints the cost of
the Fable (premium) attempts, and makes each stage, fix and phase commit with
its trailers. The builder runs the stage's checks with `build-check.py
checks` as its last step, and the gate reuses that run instead of running
the checks again when it passed, for the brief's commands, on the same tree
(a fingerprint of HEAD and the uncommitted paths). A stage's checks run
only its own tests (plan-check warns `checks-scope` for a pytest check
that runs a whole test file); the project's whole test suite runs once per phase
(see the phase driver). Every attempt goes into the stage file's
`record`, with its seconds where they were timed, and `phase.md`'s status
is rendered from the records, so a resumed session picks up where it
stopped. The phase reviewer returns its findings and verdict as structured output, and
the driver writes `review.json` in the
phase folder from it, with a closed list of finding types and an action for each:
fix or remove it, ask the user, report a gap in the plan, or `note` it, which
recommends keeping the code as it is and says why.

### Measuring practice

`build-check.py checks` also measures the stage's changed files from the
commit before the build, and `audit.py` measures a whole repository, both
through the `pd.measure` package (standard library only). Python is
parsed with `ast`; Go with Go's own parser, through `go run` of
`plugins/phased-delivery/pd/measure/measure-go/main.go`, so measuring Go needs `go` on PATH. Test files
are never measured: plan-check's test-file pattern, or names ending
`_test.go`, `_test.py` or `conftest.py`. A file that cannot be parsed is
listed as not measured with the reason. A `.py` or `.go` file that no `linters`
entry covers is not listed as not measured for that; a changed file of another
type that none covers is listed as the bare path. A file of any type whose
linter could not run (executable missing, timeout, nonzero exit with no report
line), or that a `linters` entry matches but whose path starts with `-` (never
passed to a linter), is listed as `<path>: <reason>`, with no finding and no
gate failure.

The measurer yields `{findings, not_measured}` and `checks` exits 1 on a high finding.
A finding has a `kind`: `limit` (a value the change took past its limit),
`growth` (a value already past its limit at the base that the change
raised; one not raised gives no finding), `split`, `dense` (comprehensions
with two `for`s, nested conditional expressions), `boundary`, `duplicate`,
`orphan` (a definition whose last non-test reference the change removed),
`unreferenced` (a new definition nothing references), `residue` (unused
locals, unreachable or commented-out code, one-call forwarders, aliases,
comments about the change, old names), `forbidden` or `lint` (a line a `linters`
command reports, on a changed line only, at the entry's level with the
command's first word as metric). An explicit re-export
(`x as x`) counts references in every non-test file of its language; any other
import, and a module-level `_` name, counts them only in its own file. A test
never keeps code alive. A new private function with one caller that hands back more than
2 values is a medium `split` finding (`private_returns`). A module body and a
class body outside its methods are each measured for `statements`, `nesting`
and `branches` as a function is, counting logic only (imports, definitions,
docstrings and plain assignments are free); a finding names them `<module>` or
the class. The default limits are:

| Metric | Limit |
| --- | --- |
| `statements` per function | 25 |
| `nesting` | 3 |
| `branches` | 10 |
| `params` | 5 |
| `returns` (values a return hands back) | 4 |
| `file_lines` | 500 |

A value up to 1.25 times its limit is `low`, up to 1.5 times `medium`,
beyond that `high`; growth of a file is `medium` and growth of a function
one level above its value's. A high finding (or medium, under `fail_level`
`medium`) fails the stage gate like a failed check; `checks` prints each finding on stderr as `[measure-NN.n-script]
<finding JSON>` and `record` keeps them on the attempt as `measured`.

The practice settings come from two optional files: the repository's
registry `.phased-delivery/helpers.json` and the plan's `build.json`, whose
entries win by name or key:

```
{"helpers": [{"name": str, "rules": str, "forbid": [regex],
              "interface": {"where": path, "shows": str}, "exempt": [glob]}],
 "limits": {"statements" | "nesting" | "branches" | "params" | "returns" | "file_lines": int > 0},
 "premium_reviser": bool,
 "linters": [{"files": glob, "command": [str], "level": "low" | "medium" | "high"}],
 "fail_level": "high" | "medium",
 "check_rules": [{"files": glob, "tests": path}]}
```

`check_rules` (both files' lists are joined) makes plan-check report a
`checks` error for an unbuilt stage that edits a file matching `files` (an
fnmatch glob; `*` crosses `/`) when no check command of the stage contains
the path `tests`; an invalid entry is a settings error.

`linters` (both files' lists are joined; build.json's entry replaces the
registry's with the same `files`; `level` defaults to `medium`) runs each
entry once from the repository root, as an argv list with no shell and the
files to lint appended, and cuts a run off after 120 s. In the stage gate and
the phase review's measurement these are its matching changed non-test files,
`.py` and `.go` included, and its `lint` findings fail the gate by the
`fail_level` rule below like any other. The test step also runs the entries on
the test writer's files (see The phase driver).

`fail_level` (default `high`) sets the lowest measured level that fails the
stage gate: with `medium`, each medium finding counts as high.

A helper names a shared function the project wants used: code outside the
helper's interface file and its `exempt` globs that matches a `forbid`
pattern is a high `forbidden` finding, and the builder's context pack lists
the helpers. An invalid file stops run-phase with exit 2 and is an error in
plan-check, which also warns when a stage's files are already past a limit.

No agent grants itself an exception: there are no waiver comments. The only
way past a limit is a brief's `allow` entry, written by a planner, which
lets one metric up to a `value` at one `where` (`path:function`, or the path
for `file_lines`) and must cite, in `cites`, the contract or external
interface that forces it (stage.schema.json, `allow`). `forbidden` findings
are never allowed.

### New test cases

A branch may add few test cases: 2 new surviving cases per phase. A case is
each id pytest collects (each parametrized row), or one per Go test function
and none per subtest. A phase is the repository-relative folder, its last part
of the form `NN-name`, in a commit's `Plan:` trailer, or without one its
`Phase:` trailer; any other value, such as one that is absolute, starts `./`
or ends `/`, counts as unphased. On a branch with phase commits unphased work
may add none; on a branch without them it may add 2 in total.

Builders and fixers add none, except that a `tests` stage's first or reopened
build adds the cases of the tests its brief lists as `writes`. The test
writer adds cases only through test functions it defines, within what the
phase has left.

The `test_limit` setting in build.json defaults to 2 and can lower the
phase's limit to 1; a higher value counts as 2. It applies to plan-check, the
build gate and the writer. The commit hook and the pull request check always
use 2.

In a repository with `.py` files the build gate, the test step, the commit
hook and the pull request check all collect with the Python that runs them and
its pytest, or with the command in `PHASED_DELIVERY_PYTEST`.

- **plan-check** reports `tests-limit` when a phase's unbuilt `tests` stages
  declare more writes than the limit.
- **The build gate** refuses with `adds <n> test cases, ...`, or
  `test cases not counted: <reason>`. The changes are undone and the try is
  retried like any rejected one.
- **The writer** gets the same refusals and one send-back; still refused, its
  changes are undone.
- **The commit hook** refuses before git runs. It compares with the merge base
  of the target named by the git setting `phased-delivery.base`, or without it
  the remote's default branch, then local `main` or `master`, and refuses when
  none resolves. Only `cd`, `git add` and `git status`, `diff`, `log` or
  `show` may precede the commit in the command. It acts only on the agent's
  `Bash` commands, misses a subcommand held in a variable (`git $verb`,
  `$GIT commit`) and does not see what the repository's git hooks change.
- **The pull request check**, `case-gate.py check --base REV [--head REV]`,
  exits 0 within the limit, 1 over it and 2 when the cases cannot be counted.
  This repository's `pytest` job runs it on pull requests; another repository
  has to add that step. CI is the final check.

What the check does not guarantee:

- Trailers are written by the commit's author.
- A change to the gate itself shows only in the pull request diff.
- Removing new cases frees their places. Pytest's row ids decide whose place
  a removed row frees.
- Deleting tests the base had earns no credit, and restoring a test to its
  base count costs nothing.

### The phase driver

implement-in-phases does not run the phase loop itself: for every phase it
runs `plugins/phased-delivery/scripts/run-phase.py <phase dir>`, which
prepares the phase, routes, builds, gates and commits each stage, runs the
review and its fixes and finishes the phase. Every step is a headless call at the model and thinking level the routing gives (the rules are in
[build-guide.md "Route each stage"](plugins/phased-delivery/skills/implement-in-phases/build-guide.md#route-each-stage)). The
plan's `build.json` has four required keys, `instructions`,
`subject_suffix`, `trailers` and `suite`, the command that runs the
project's whole test suite from the repository root (`''` for none), and
the optional practice settings `helpers`, `limits`, `linters` and `premium_reviser`
(see Measuring practice), the optional test step settings `test_command`
(a string: a command run through `sh -c`, with the new tests' `path::name`
or `path::Class::name` ids appended, each shell-quoted; unset runs no new test), `test_limit` (an integer above 0, default 2; see
New test cases) and `test_review` (a boolean, default true;
`false` turns the test-reviewer pass off), `build_tool` (`claude-code` or `codex`), `driver_briefs` (a boolean, default
true; `false` sends every stage to the brief call), `review_pair` (a string, a pinned row for the review) and `stage_pairs`, `{"NN.n": "<model> <effort>"}`, a
row of `models.md` per stage where that stage's builds and fixes start the ladder
(a premium pin applies only while the premium cap has room, else the ladder
starts at the top standard row).
The driver runs it once per phase, before the review, which sees its result
(a run that passed on the same commit is reused, so a review restarted after
a halt does not run it again), and again after the review's fixes when a fix
was committed or its last run failed. The suite is not the new tests' run
below. For a pytest suite with pytest-xdist,
add `-n auto` to run it in parallel. The review's findings for a stage are fixed in one call per stage.
A `note` finding is recorded as `noted` in `phase.json` and reported, and
does not halt the phase. A
builder sees its own stage's packet, the only plan text it is given, holding
a `Brief written by: the driver` input line when the brief still holds the driver mark (the driver wrote it and no prepare or revise call changed it),
`Outcomes:` (every outcome for a docs stage) before the stage's brief and
ending with `Check times:` (each check command's last recorded seconds), and
a context pack of the current
lines of the code its brief cites, found by their shows words: in the cited
file, then in its tracked sibling files (text, at most 1 MB), else the lines at the phase's base headed
`as of <base> (changed by this phase)`. Each is widened to its enclosing
Python function or class or Markdown section when that is under 150 lines.
The pack also holds the module-level helper functions of the Python test
files it edits, `Design text:` (each spec or design section the brief
quotes), the diff of its files since the phase began and, for a docs stage,
`Plan changes:` (the paths changed since the plan's start). A retry after a
failed try gets `- Previous try failed:` lines with each failing check and
the end of its output. The review sees
the phase's diff made with `git diff --function-context`, so each change
shows its whole function, and the context pack of the whole phase. A fix
is recorded with `--fix-test PATH`, repeated
per file: it may change only the outside test files its findings name in
`file` or `fix_paths`, saved as the attempt's `tests_outside` and listed in
the report's `Fix test files:` section. A reopened stage's rebuild may change
no outside test file, and any other changed outside test file fails with
`changed files outside the stage`. A fix that deletes a Python `test_*`
function or method, or a Go `func Test*`, from a test file it changed is
accepted; the driver adds a `by: driver` finding of type `test`, level
`medium`, action `note` (a removed test warning, never a gate finding), listed
in the report's `Review findings:`.
A build records its session; a fix on the stage's accepted build's model and
effort forks that session, and a fix on another model starts with no session.
The driver runs a phase's prepare step only for an open assumption, an
`at build:` note or a failing `plan-check.py`; otherwise it prints and
reports `skipped (nothing unresolved)`. A citation's line numbers are only
hints, so code that moved since planning does not make plan-check fail.
Before a phase's first build, the driver runs `plan-check.py --relocate NN
--base <start commit>`, which rewrites the `where` of each `code_read`
citation whose shows words left the cited lines but are found now, in the
stages with no attempt and no pinned revision; a failure halts
`revise-failed`.

In a repository that tracks the phased-delivery plugin itself, the driver
re-executes that plugin as of the phase's start commit, extracted to
`<plan dir>/runs/<phase dir>/plugin-<short commit>/`, and prints
`plugin: repo at <short commit>`, so the phase's own edits to the plugin
never change the driver building it.

When a step cannot go on (a brief
that cannot be built, a review question or plan gap, a suite that still
fails after the fixes (`suite-failed`), a sign-in or service failure) the
driver writes a halt into `phase.json` and exits 10; the session does what
the halt's `next` says, asking you where the skill says to, and reruns it,
which resumes from the records. The rerun clears the halt, but each halt is
also kept in `phase.json`'s `record.halts` list, oldest first, with its
`step`, `stage`, `reason`, `detail`, `raised` and `cleared` times (`cleared`
is null while the halt is open), so the history survives deleting `runs/`.

A phase is finished when its record has `built` and every stage is done. A run
on a finished phase prints the report, exits 0 and changes nothing outside
`runs/`. Raising the `revision` of a built stage's brief, or adding a stage file
with a full brief, leaves a stage not done. The next run then removes `built`,
builds each such stage, a committed one as a fix, reviews the phase again, runs
the suite and finishes it. The phase does not read as built until that finish,
also after a halt.

Between the last stage's commit and review round 1 the driver runs the test
step, whose records are in the phase's `record.tests`. One `test-writer` call
(`test-writer.md`, sonnet medium, with a dollar cap) writes tests for the
plan's outcomes that name this phase, within the cases the phase has left;
with none left it is not called. Tests are
optional: no phase requires one of the step's own, only a test that passes the
value rules is kept, and a phase whose writer writes none, or whose test
reviewer removes all of them, ends with no new test and is built as any other.
A test a `tests` stage wrote is required by the plan: the writer counts the
outcomes those stages cover as covered and writes no test for them, the lists
of existing tests given to the writer and the test reviewer leave out the test
files of the `tests` stages, and the test reviewer never gives `cut` or
`remove` to such a test. The writer's inputs
list those outcomes, the phase's role, why, after and test budget (no stage
`behaviour` text), the phase diff command, `test_command`, the cases left and the
tracked test files that import a file the phase changed. Its report is sent
back once, with each problem named, when it breaks the case rules (see New
test cases),
a new test's assertion that no part lists, or a phase outcome in none of
`tests`, `covered` and `skipped`; a second failing report rejects the call. A
writer call that leaves a non-test file other than `CONVENTIONS.md` changed is
undone and recorded as rejected. The tests are committed alone: every path of
that commit is a test file or `CONVENTIONS.md`. Unless build.json sets
`test_review` to false, one read-only `test-reviewer` call (`test-reviewer.md`,
opus medium) then reviews the test diff and gives each new test a verdict,
`keep`, `cut` or `remove`; changes to protected repository or plan files are
restored and the call is rejected, so its verdicts are not applied. Run artifacts,
cache files and ignored repository files outside the plan are excluded from this
comparison.
The driver deletes the `remove` tests. Each `linters` entry (see Measuring
practice) whose `files` glob matches a test file the writer created or changed,
`.py` and `.go` included, runs on those files; with no matching entry nothing
is linted. The `cut` verdicts and the report lines on added lines go to the
writer's one resumed call, together or either alone, also when `test_review` is
false. The resumed call adds its tokens, cost and seconds to `record.tests.writer` and counts in its `calls`. The result is committed as test files only and the reviewer is not
called again. Last the driver runs `test_command` once through `sh -c` from the
repository root, with each new test's `path::name` or `path::Class::name` id appended and
shell-quoted, so shell syntax in it works (no new test runs when
`test_command` is unset). It also lints again: each line still reported is a
`structure` finding of kind `lint` in `review-tests.json`, at the entry's
level. Each test failure becomes a `test` finding in
`review-tests.json`: a blocking `fix` of the non-test file its first deciding
part names, owned by that file's stage, which the round-1 fix ladder takes to
a stage fix, or a `note` when no part names a non-test file. The test file is
not changed to make it pass.

When the repository root holds `CONVENTIONS.md`, the inputs of the planner,
builder, fixer, reviser, prepare, conformance, structure and
test-writer calls carry ``- Conventions: `<top>/CONVENTIONS.md` ``; without
the file no call's inputs hold the line, and the test-reviewer call and the
items-step calls never get it. The conformance review's inputs also list,
under `- Tests the phase changed or removed:`, each existing test the phase
diff changes or removes as `file::name (changed)` or `file::name (removed)`,
or `none`; a change the brief's behaviour and failed check leave unexplained
is a `test` finding. A test a `tests` stage lists that is missing or weakened
is a finding too; of the stage commits, only a `tests` stage's may add test cases.

The review is three passes on the phase's diff, all its stage and fix
commits, two of them model calls: conformance (`phase-reviewer.md`, on the
review route, written by the driver as `review.json`) and structure
(`code-reviewer.md`, shown as `code-reviewer` in its calls, written as
`review-structure.json`; its internal key stays `structure`). The third
makes no call: tests (`review-tests.json`, round 1 only, the driver's findings
from the failing new tests). Conformance and structure review edits are restored;
only changes to plan files or the user's preexisting paths reject the answer.
The driver retries a rejected review once, then halts `review-invalid` if it
is rejected again. Each reviewer
returns its findings and verdict as structured output; a report breaking the
practice finding rules is asked for once more, with a `- The last report's
problems:` line naming the rule, and a second such report halts
`review-invalid`. The structure pass runs on the pair routed with
`--role pass` and gets the phase's files measured from its start commit
and the phase's plan decisions (those naming the phase or `all`). It
adds the findings the measurer cannot see, or marks a measured one
`mismeasured`, and looks for a better alternative: one that
lowers a measured value, raises none past its limit and keeps behaviour. The
driver rules on the structure pass's measured findings itself
by a decision table and records them with `by: driver`: a high or medium
finding, any growth and a low finding on edited code (code that existed at
the base) are fixed; a low finding on added code is noted. The other
measured kinds (`duplicate`, `orphan`, `unreferenced`, `residue`,
`forbidden`) are measured at the stage gate only, where a high one fails
the stage: no review pass takes them.
Conformance runs once; the structure pass with any round-1 entry runs a second
round (`review-structure-r2.json`) that makes no
call: the driver measures again and rules on what is left by round 1's
rulings, building only a `local` fix and noting the rest. Findings are kept in
`record.findings`, keyed by pass, round and index.

A high measured finding never halts to you by itself. At the gate, the
stage's next builder sees the last attempt's high findings; a size kind
(`limit`, `growth`, `split`, `dense`) on the second attempt of a revision,
a `boundary` finding (another module's private name), or an orphan
defined outside the brief's files, goes to the reviser as a
`practice: stage NN.n` problem, and other kinds climb the builder ladder
first. A review fix that fails is routed the same way in round 1, and a
failed fix may restart the review once per phase. Each review finding
carries `fix_paths` (the files its fix edits) and `removes` (the names it
deletes), both required arrays that may be empty, and the script routes
every finding before any fix try. The test paths its findings name, caches
and the plan folder do not count as outside the stage; a `bug` finding names
the file for its regression test in `fix_paths`. A finding whose
`fix_paths` all belong to one other stage moves to that stage with no fix
try on its own. A finding whose `fix_paths` no single stage holds, whether
they reach outside every stage or split between its own stage and another,
goes to the reviser without a fix try, once per phase in round 1 and noted
after that, as after a stopped fix. A finding whose `removes` names a
contract in the plan's `existing`, `provides` or `uses` halts `plan-gap` in either
round, with no fix try, because only a plan change can settle it. A finding
with empty `fix_paths` still reaches the fixer: a fix whose finding needs
another stage's files stops with `outside <paths>` and moves, with no step
up, to the stage that owns them, or to the reviser, so the routing saves
tries and the stop stays the guard. A moved fixer that stops goes to the
reviser. Before each stage's fix
the driver measures again, and a measured finding an earlier fix resolved is
marked fixed without a call. The stage's second
practice revision runs the reviser on the top pair, once per phase, only
when `premium_reviser` is on (the default) and the Fable week has room (see
Models). The reviser is given the fixer's reason and the decision the
fixer named. When a stopped fix in round 1 names a plan decision of its phase
and the reviser answers `unchanged` with the decision confirmed, the fix ends
with its findings `noted` (each review finding records `waived` with the
decision and the fixer's reason) and the run goes on. Otherwise, including an
unconfirmed decision or an id the plan does not hold for the phase, the
reviser's answer counts as before: `unchanged` or `escalate`, or a third
practice revision, halts `practice-unresolved`: the session then revises
the whole plan once for those findings and reruns, and a second such halt on
the stage stops for you to review the run and the skill.
The session itself builds only a stage
marked `session_only`. Every model call goes to Claude or Codex by the
[tool choice](#choosing-the-tool) below.

The driver keeps its logs in `<plan dir>/runs/<phase dir>/<UTC start>/`:
`feed.log` and a folder per model call. A resumed or forked Claude call's `progress.log` result line shows `$<own> (session $<total>)`, or `session $<total>` when the earlier cost is unknown. A pick held at net 0 names its pin source: build.json, the held session or the step-up try. A try rejected after its checks passed prints `stage <id>: rejected after its checks passed: <why>`. Every feed line starts with a label:
`[<job>[-<scope>]-<model>-<l|m|h>]` for a model call or
`[<job>[-<scope>]-script]` for none, such as `[driver-script]`,
`[check-01.1-script]` or `[build-01.1-<model>-<letter>]`. A model's command that
failed reads `command exit N:` with the check that failed or the end of its output (a search
that found nothing is no failure), and `tool error:` is a tool that could not run. `runs/` holds its own `.gitignore`,
so git ignores the logs; `--work DIR` puts them elsewhere. Its report has a
`Fix test files:` section after the review findings, a
`Outcome tests:` line with the `Outcomes without a test:` the test writer skipped and why, a
`Prepare:` line (`run`, `skipped (nothing unresolved)` or `not run (halted)`),
a `Builds: claude-code N, codex M` line counting build and fix attempts,
a `Calls: claude-code N, codex M` line counting recorded attempts and runs
(the planning report and the assessment fact sheet print it too),
and a `Time:` line after it, summing the phase's seconds by step
(builds, fixes, checks, suite, prepare, revise, review), then the model's own
API time and its output tokens per second; entries recorded
without times, such as those of plans built before times were kept, count as
unknown. After the `Time:` line, a `Reads:` line counts the lines builds,
fixes and runs read beyond their context pack and their test runs (`Reads: N
lines beyond the pack, M test runs in K calls`, with `(U unknown)` for
entries recorded without them, or `none`). A finished phase's report ends
with the stage-stats table, see below.

Every call (builder, fixer, reviewer, preparer, reviser) reports how the
process served it in the report's `process` field, a sentence or none. The
driver stores it as `feedback` on the stage's attempt or the phase's run, and
stores nothing for none.

Each call's report may hold `handoff` lines, at most 50, for later sessions.
The driver keeps them as `handoff.json` in the call's folder, with the writing
call's label, stage, model, effort, commit and whether the try failed, and
gives a phase's later calls its own handoffs. A dependent phase gets its
dependency's review handoff, the pruned summary, and any after it, or all of
that phase's handoffs when it has no review handoff. A review, prepare or
practice call's inputs carry at most 300 lines of handoffs; past that the
earliest are dropped, dependencies' first, and the pack says how many. A build,
fix or stage-revise call carries its own phase's handoffs inline, up to 150
lines; `context.md` in its folder holds every handoff, uncapped.

Some tools, Codex among them, let subagents use a different model only when the
user asks. To allow it, add to the project's `AGENTS.md` or `CLAUDE.md`:

```
Use phased-delivery model selection to choose subagent models.
```

Without that line, subagents inherit the session's model and only the effort
level follows the routing. If your account lacks a model the tool lists, say so
in the project instructions (for example "Fable is not available on this
account") and the planner leaves it out.

Only mechanical stages get a cheap pick (no judgment, no dependent steps,
checked by commands); the cheapest models copy precise changes well but
misreport their own actions, so the implementer checks that work itself.

### Choosing the tool

Neither Claude nor Codex is the default. Each call's tool is chosen among the
tools that are not out, in this order:

1. The preferred tool: the tool of the row a `build.json` pin names
   (`stage_pairs`, `review_pair`, `plan_pair` or `outline_pair`), else, for
   builds and fixes, `build_tool` (`claude-code` or `codex`).
2. The tool the exchange already uses. An exchange is the calls that continue
   one session, such as a stage's builds and fixes.
3. The tool with the lower figure: the higher of percent used minus percent of
   the window elapsed, over the five-hour and the weekly window.
4. The tool whose fullest window is less used.
5. The tool whose cheapest offered row costs less in `models.json`.
6. On a complete tie, the tool with the lower SHA-256 digest of the exchange
   key and tool name. The same work chooses the same tool across processes and
   availability-file order; different work can choose either tool.

A pin and `build_tool` are preferences: while the preferred tool is out, the
other one takes the call, on the row its needs give there. The feed says
`LABEL on TOOL: claude-code F, codex F`, with `none` for a tool with no
reading, then `; override build.json KEY` when a preference was followed,
`; build.json KEY passed over: TOOL REASON` when its tool was out, and `; kept`
when the exchange kept its tool. The call's `split` record holds `tool`,
`figures`, `override`, `kept` and `unavailable`; when the final tie rule decides,
the feed says `final tie rule` and `split.tie` records the exchange key.

A tool is out for one of these reasons;
[codex.md](plugins/phased-delivery/skills/plan-in-phases/codex.md) gives each
one's fix for both tools:

| Reason | Holds when | Ends |
| --- | --- | --- |
| `off` | the user's switch is off | at a later reading |
| `not-installed` | the command is missing | at a later reading |
| `signed-out` | the tool's sign-in status says so | at a later reading |
| `cannot-run` | a call was refused as signed out while the status says signed in, or a Codex call ended with no usage reported and no other reason | after 15 minutes |
| `model-refused` | the account does not offer the row's model | with the run |
| `exhausted` | a call was refused for usage | at the window's reset |
| `at-limit` | a window is 95 percent used or more | at the window's reset |
| `stalled` | a call stalled twice and the other tool was not out | after 15 minutes |
| `no-row` | `models-available.json` offers no standard row of the tool | at a later reading |
| `sandbox` | Codex's own sandbox cannot start | with the run |

An `exhausted` refusal holds the tool until a future finite reset, or for 15
minutes after the refusal if the reset is missing, non-finite or passed. An
`at-limit` reading with a missing or non-finite reset holds it for 15 minutes
after the reading; a future reset holds it until that time. A window whose reset
has passed does not put the tool at limit or clear an existing hold.
The feed says `TOOL unavailable: REASON; returns TIME; fix: FIX` once per tool
and reason, without `returns` when no time is known, and nothing for `off`.

After every refused or stalled try, including the first stall, the driver
restores the per-try snapshot of protected repository files, their staged index
entries and the plan folder, including ignored or external plans. It restores
pre-existing worktree bytes, symlinks and untracked files and removes added
files covered by the snapshot. Of mode changes, it detects only the owner's
executable bit. Run artifacts, caches and ignored repository files outside the
plan are excluded from comparison and restoration.
A fresh snapshot before each try preserves edits made during a wait. If restore
fails, the run halts `build-error`, names the affected paths and retained backup,
and makes no further call, restore or commit. After a refusal, or a second stall
while the other tool is not out, it marks the tool out and runs the work again
as a new session with the full input on the tool the choice then gives. The feed says `LABEL moved: TOOL REASON, returns
TIME; again on TOOL MODEL EFFORT`. The refused call is recorded as `moved` with
the tokens and cost known, counts as no try, and keeps its call folder under a
name ending in `.rejected-N`.

With both tools out, the run waits for the earliest time a tool returns at, the
weekly reset included. When neither has one, the driver halts `no-tool` with
each tool's reason and fix; apply one, then rerun. For `no-row`, the detail
names the availability file and gives the command to add a missing entry, or
identifies an entry without a standard row or a validation error to correct.
It gives the command to write picks with the applicable paths and table, then
says to rerun the stopped command.

`AI_CLAUDE=off` and `AI_CODEX=off` each put that tool out: the drivers then
never run it, including version, sign-in and usage queries in model selection,
and the switch wins over a pin and `build_tool`. A newly added entry for an off
tool has version `unknown`; existing entries remain. Unset the switch to make
the tool eligible again.

Setup: for both tools to be used, install both CLIs and sign in
(`claude auth login`, `codex login --device-auth`). Neither reading calls a
model. Claude's is the newest of `claude -p /usage`, the status line's saved
file and the run's streams; Codex's comes from its app server, else its newest
session log. For the status line to add a reading, it must save its JSON. In `~/.claude/settings.json`, set `statusLine` to
`{"type": "command", "command": ...}` with this command (as a JSON string,
quotes escaped):

```sh
d="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"; t="$d/claude-usage.json.$$"; find "$d" -maxdepth 1 -name 'claude-usage.json.*' -mmin +1 -delete 2>/dev/null; cat > "$t"; if grep -q '"rate_limits"' "$t"; then mv "$t" "$d/claude-usage.json"; else rm -f "$t"; fi
```

To keep a status line of your own, run its command reading `< "$t"` right
after `cat > "$t";`. ai-coding
sandbox images with `AI_CODEX` support set this up themselves. The usage
data needs a Claude Pro, Max or Ultra plan. Set `CODEX_BUILD_SANDBOX=danger-full-access` only when the session already runs in a sandbox container where Codex's own
sandbox cannot start (the ai-coding sandbox already sets it).

### Tracking which model did what

implement-in-phases commits each stage on its own (`build-check.py commit`), with trailers for the
stage, plan, model, effort, attempt, token count, cost and seconds
(`Seconds:`, `unknown` when untimed), the lines read beyond the context pack
(`Beyond-Pack:`), the test runs (`Test-Runs:`), the output tokens
(`Output-Tokens:`) and the model's API seconds (`Model-Seconds:`), each
`unknown` when not measured, and gives later fixes to a stage their own commits marked
`Fixes-Stage:`; a fix counts toward the stage of its own `Plan:` trailer, or
the stage id alone when it has none. When the plan is
done, it writes `work-report.md` in the plan directory: per model and
effort, the stages built, how many were right first time ("clean": accepted
on the first dispatch and never fixed), failed tries, fixes needed, tokens
spent, time spent (the Time column; commits without `Seconds:` count as
unknown), lines read beyond the pack (Beyond pack), test runs (Test runs),
wasted tokens, build tokens per stage and output tokens per second of model
time (Out tok/s), and a short reading of which models earned
their place in routing.
The tables come from a command you can run on any range yourself (it runs
`pd`, and sorts the model rows by model, then effort):

```
sh plugins/phased-delivery/scripts/stage-stats.sh [rev-range]
```

### Assessing a plan

The `assess-delivery` skill assesses how a plan's planning and build went:
ask to assess, evaluate or review a plan's delivery. implement-in-phases runs
it itself after the last phase's work report. It starts from a fact sheet
that a script prints as Markdown on stdout, writing nothing:

```
python3 plugins/phased-delivery/scripts/assess-run.py PLAN_DIR [--repo R] [--transcripts DIR] [--codex-sessions DIR] [--fable-rates [--plans DIR]]
```

The command runs `pd` (`python3 -m pd.cli.assess_run`). `--fable-rates`
relearns only the Fable week's rates (`percent_per_usd`, `fable_weight` in
`fable-week.json`) from the call folders of the plans under `--plans` (default
the plan directory's parent); it is the one option that writes, and nothing
writes observed levels (`--observed` and `--table` are gone).

The sheet covers time, tokens by role (a `fix fork` row apart from `fix`),
failures, halts (from `record.halts`),
revisions, a Planning calls section that counts each layer's calls by step (draft, items,
retry, check; a check run is no plan review round) with a revise line per revise after a review and a
step-up line per step-up try, a `Driver briefs: N of M` line and an `Item verdicts:` line (answers
counted by kind, verdict, model and effort, shared with the planning report), review findings, a Tests section after them (one line per phase whose
`record.tests` has a writer or test-reviewer call, with model, effort, tokens,
cost, seconds, tests written, verdict counts, skipped outcomes, proposed
conventions and the keep rate such as `keep rate 2/3`, then a `- Plan:` line
with the keep rate and writer call count (summing `calls`, or 1 per record without it), or `None.`), the calls' process feedback, the planning and
build sessions found in the Claude transcripts (`--transcripts`, default
`~/.claude/projects`), Codex planning logs under `--codex-sessions`
(default `$CODEX_HOME/sessions`, else `~/.codex/sessions`), and the stage-stats tables. A session counts when its
transcript names the plan directory; other work in the same session inside
the plan's time windows is counted too, and a plan planned on another
machine shows `unknown`. The skill adds its reading and saves the report to
`${XDG_CONFIG_HOME:-~/.config}/phased-delivery/assessments/<repo>/<plan>-<YYYY-MM-DD>.md`
(`-2`, `-3` when the name exists), outside git, since a merged plan's
directory and records are deleted. It never commits the report or edits the
plan. Input sizes come from each call's `inputs.json`; a run from before it
shows them, and the context reads, as unknown. The Reading has a
`### Planning revises` bullet after `### Revisions`.

### Auditing a repository

The `audit-practice` skill measures a whole repository outside any plan:
ask to audit or measure a project's code quality or find its worst
functions. It runs

```
python3 plugins/phased-delivery/scripts/audit.py --repo DIR [--hotspots N] [--review --available PATH] [--no-lint] [--out PATH]
```

which measures every listed non-test `.py` and `.go` file, plus each file a
registry `linters` glob matches, as new code (every line counts as new) with
the repository's registry, ranks hotspots (a function, or a file for
file-level findings) by their findings weighted low 1, medium 3, high 9,
and with `--review` has the structure reviewer suggest refactors
for the top 10 (`--hotspots N`), each on a temporary copy of the files. Each
hotspot review runs on the [chosen tool](#choosing-the-tool), and a refused one
moves to the other. When no tool is left and neither has a time it returns at,
the remaining hotspots are noted as not reviewed. The
report has `## Hotspots`, `## Findings` by file, `## Not measured` and
`## Helper candidates`, which lists each module (a `.py` file or Go package
directory) imported by 3 or more non-test files outside its own directory that
no registry helper's `interface.where` names and no `reference` glob matches,
with its importers and a draft registry entry. A linter command can be any
program, so the skill shows the user each registry `linters` entry's `files` and
`command` first and passes `--no-lint` unless the user agrees; `--no-lint` starts
no linter and leaves out the files only a `linters` glob adds. The skill saves it to
`${XDG_CONFIG_HOME:-~/.config}/phased-delivery/assessments/<repo>/audit-<YYYY-MM-DD>.md`.
It reports only: it never edits, commits or plans in the repository.
The command runs `pd` (`python3 -m pd.cli.audit`). `audit.py` exits 0 even with high findings, and 2 on an invalid registry, an
`--out` inside the repository, or a `--repo` not in a git repository.

## Use

In the AI coding sandbox, set the repository in `sandbox/.env`:

```
CLAUDE_DEV_PLUGIN_REPO=bryanwieg/ai-coding-plugins
```

Every Claude session then loads these plugins straight from a Git clone in its
state volume. The clone is fast-forwarded at launch when it has no local
changes, edits apply after `/reload-skills` or `/reload-plugins`, and pushing
is always an explicit step.

Outside the sandbox:

```
claude --plugin-dir plugins/phased-delivery
```

or add it as a marketplace:

```
claude plugin marketplace add bryanwieg/ai-coding-plugins
claude plugin install phased-delivery@ai-coding-plugins
```

### Codex

```
codex plugin marketplace add bryanwieg/ai-coding-plugins
codex plugin add phased-delivery@ai-coding-plugins
```

A session of either tool drives plan-in-phases and implement-in-phases, and
the drivers' model calls run on whichever tool the
[choice](#choosing-the-tool) gives. A Codex session's models step needs no
Claude session, and a session-only stage records tool `codex`.
`assess-run.py` counts Codex planning sessions using `--codex-sessions DIR`
(default `$CODEX_HOME/sessions`, else `~/.codex/sessions`).

Codex lists the skills as `phased-delivery:plan-in-phases` and
`phased-delivery:implement-in-phases`. It runs a hook only after you approve
it, so approve the plugin's three hooks when Codex asks; until then the skills
work, but the reminders and the commit check are missing. To update, refresh the marketplace
and add the plugin again, then start a new session:

```
codex plugin marketplace upgrade ai-coding-plugins
codex plugin add phased-delivery@ai-coding-plugins
```

## Adding a plugin

1. Create `plugins/<name>/.claude-plugin/plugin.json` and its `skills/`.
2. Add the plugin to `.claude-plugin/marketplace.json` with
   `"source": "./plugins/<name>"`.
3. Run `claude plugin validate .` before committing.
