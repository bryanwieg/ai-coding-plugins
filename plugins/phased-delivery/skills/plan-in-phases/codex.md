# The two tools: Claude and Codex

Both tools take part in the same two ways, through the same router, call
interface and usage readings. Neither is the default.

- **As the session:** a session of either tool plans and implements. A stage
  that sets `session_only` is built in the session, as the session-only halt
  says, and recorded with the session's own tool.
- **As the tool of a call:** the drivers and the audit run each model call,
  whatever its role, as a headless `claude -p` or `codex exec`, on the tool
  chosen below and at that tool's pick for the role.

`models-available.json` lists what each tool offers, and `models.md` holds
each offered tool's picks. How both are written is in
[model-selection.md](model-selection.md).

## How a call's tool is chosen

The choice is made among the tools that are not out (next section), in this
order:

1. The preferred tool: the tool of the row a build.json pin names
   (`stage_pairs`, `review_pair`, `plan_pair` or `outline_pair`), else, for
   builds and fixes, `build_tool`.
2. The tool the exchange already uses. An exchange is the calls that
   continue one session, such as a stage's builds and fixes.
3. The tool with the lower figure: the higher of percent used minus percent
   of the window elapsed, over the five-hour and the weekly window.
4. The tool whose fullest window is less used.
5. The tool whose cheapest offered row costs less in `models.json`.
6. In a complete tie, the tool whose SHA-256 of `KEY:TOOL` is lowest. KEY is
   the role, a fix's being `build`, then the parts of the work that apply
   (layer, phase, stage, review pass and round, audit hotspot), joined by
   colons, as in `build:01:01.2`.

A pin and `build_tool` (`claude-code` or `codex`) are preferences. While the
preferred tool is out, the other one takes the call, on the row its needs
give there. A pin that names no offered row halts `build-error`.

The feed line `LABEL on TOOL: claude-code F, codex F` shows the figures, with
`none` for a tool with no reading. It ends in `; override build.json KEY`
when a preference was followed, `; build.json KEY passed over: TOOL REASON`
when its tool was out, `; kept` when the exchange kept its tool, and
`; final tie rule` when step 6 decided. The call's `split` record holds the
same, with KEY as `tie` for step 6.

The readings call no model. Claude's is the newest of `claude -p /usage`, the
status line's file and the run's own streams; `/usage` runs again when the
newest is older than 300 seconds. Codex's comes from its app server at each
choice, or from its newest session log when the server gives none.

## When a tool is out

| Reason | Holds when | Ends | Fix for `claude-code` | Fix for `codex` |
| --- | --- | --- | --- | --- |
| `off` | the user's switch is off | at a later reading | unset AI_CLAUDE | unset AI_CODEX |
| `not-installed` | the command is missing | at a later reading | npm i -g @anthropic-ai/claude-code | npm i -g @openai/codex |
| `signed-out` | the tool's sign-in status says so | at a later reading | claude auth login | codex login --device-auth |
| `cannot-run` | a call was refused as signed out while the status says signed in, or a Codex call ended with no usage reported and no other reason in this table | after 15 minutes | claude auth logout && claude auth login | codex logout && codex login --device-auth |
| `model-refused` | the account does not offer the row's model | with the run | remove the model from the claude-code entry of models-available.json, then rerun select-models.py | remove the model from the codex entry of models-available.json, then rerun select-models.py |
| `exhausted` | a call was refused for usage | at the window's reset | wait for the reset | wait for the reset |
| `at-limit` | a window is 95 percent used or more | at the window's reset | wait for the reset | wait for the reset |
| `stalled` | a call stalled twice and the other tool was not out | after 15 minutes | read the call's stall.md | read the call's stall.md |
| `no-row` | `models-available.json` offers no standard row of the tool | at a later reading | see below | see below |
| `sandbox` | Codex's own sandbox cannot start | with the run | does not occur | CODEX_BUILD_SANDBOX=danger-full-access |

The fix of `no-row` is built for the run. It names the tool and the
available file, and says one of these:

- no entry or no file: add the entry with `select-models.py available`;
- an entry with no standard row of the table: correct the model id or `match`
  and effort, within what the account and session allow;
- input that fails validation: correct what the error it carries names.

Its commands hold the real paths, and `--table` when the run's table is not
the plugin's. It then writes `models.md` beside the available file, except in
the audit, and says to rerun the stopped command.

A refusal for usage holds its tool until the reset when that is a finite time
still to come, else for 15 minutes; a later refusal or reading may move the
return later, never earlier. A usage window whose reset has passed counts for
nothing and clears no hold. A window 95 percent used with no finite reset holds
its tool `at-limit` until 15 minutes after the reading.
The feed says `TOOL unavailable: REASON; returns TIME; fix: FIX` once per
tool and reason, without `returns` when no time is known, and says nothing
for `off`.

**Both tools out:** the run waits for the earliest time a tool returns at,
the weekly reset included. When neither has one, the driver halts `no-tool`
with each tool's reason and fix; apply one, then rerun. The audit notes its
remaining hotspots as not reviewed instead.

## What a call may not read

A planning call may not read the call folders, the kept layer sessions or its
run's transcripts. Claude's Read deny rules bar them. A Codex call is instead
checked from the commands it reports, after they ran, and may not read Codex's
session logs either. A command that names a denied path, itself or through a
symlink, or prints a line that begins with one rejects the call. A rejection
undoes the call's edits and cannot take back what was seen. This is not
filesystem isolation.

The check reads these forms, and runs none of them:

- words in adjacent quoted, unquoted and escaped parts, option values as in
  `--file=x`, and redirections;
- unquoted wildcards, which are expanded; a quoted wildcard stays literal;
- `~` and the variables the driver's environment holds;
- the script of `sh`, `bash`, `dash`, `ksh` or `zsh` given right after `-c` or
  `-lc`, the shell Codex wraps a command in included;
- in text it cannot settle, such as the script of `python -c`, each quoted
  fragment that holds a `/` and no `\`, `$`, backquote or brace.

A path is looked up from the repository, and from the folder a chain of literal
`cd` commands leads to, where only an existing path counts. Codex's events show
no other working folder.

It does not see a path that a script computes or that a substitution gives, nor
read script files or here-documents, and it expands no braces. A script passed
in any other way, as to `eval`, is one word.

## Which Codex commands count as reads

A revise must read the files its findings list
([revise-answers.md](../../shared-guidance/revise-answers.md)). A Codex command
earns that credit when it succeeds and is:

- one of `cat`, `nl`, `sed -n` with line-number print ranges, `head`, `tail`,
  `rg`, `grep` or `git grep`, naming its files as operands or with `<`;
- `nl -ba FILE` or `cat -n FILE` piped into one `sed -n`, `head` or `tail`
  that selects lines, when the output holds a numbered line;
- either of these after literal `cd DIR` commands joined by `&&`.

Quoting and unquoted wildcards are read as the shell reads them. A search of a
named file that finds nothing counts, except after a `cd`. The byte ranges of
`head` and `tail`, `-c N` and `--bytes`, count outside a numbered pipeline.

These earn nothing:

- other programs, such as `echo`, `ls`, `test` or `python`;
- commands joined by `;`, `&&` or `|` in any other way;
- output redirections, `2>/dev/null` included;
- `<` given to `git grep`, or to a search with `-r`, `-R` or `--recursive`;
- substitutions, grouping, background commands and here-documents;
- variables, except `$NAME` inside double quotes in an option's value or later
  in a search's pattern operand, as in `rg -e "$NAME" FILE` or
  `rg "id=$NAME" FILE`; file operands, `head` and `tail` counts and `sed`
  scripts must be literal;
- an option the reader does not support; for a search these include the ones
  that list files or silence it, such as `-l` or `-q`, and `-m`, `-c`, `-f` and
  `--include`;
- a `head` or `tail` count of zero or written with `-`, as in `head -n -3`;
- a folder search that names no file;
- a command with a file that is missing or cannot be read.

## When a tool refuses a call

The driver puts the files, the index and the plan folder the call changed
back as they were before it, uncommitted work included; a failed restore halts
`build-error`, naming the kept backup. It then marks the tool out and runs the
work again on the tool the choice then gives, as a new session with the full
input. The feed says `LABEL moved: TOOL REASON, returns TIME; again on TOOL
MODEL EFFORT`. The refused call is recorded as `moved` with the tokens and
cost known, counts as no try, and keeps its call folder under a name ending
in `.rejected-N`.

A Claude call that failed was refused for usage when the last
`rate_limit_event` object of its stream has `rate_limit_info.status`
`rejected`; text that quotes the event or a quota phrase does not count. It was
refused as signed out when `claude auth status` says so. A Codex refusal exits
9 and leaves `unavailable.json`, with the reason and Codex's message, in the
call folder. Codex's sandbox diagnostic counts only when it begins the output
of a command that failed. The reset of an `exhausted` tool is the latest one
among its windows 95 percent used or more, and is unknown when there is none.

## The user's switches

- `AI_CLAUDE=off` and `AI_CODEX=off` each put that tool out. The drivers then
  never run it, not for a reading either, and `select-models.py available`
  does not ask it for its version. The switch wins over a pin and
  `build_tool`.
- `build_tool` in `build.json` names the preferred tool of builds and fixes.
- `CODEX_BUILD_SANDBOX` is the sandbox of Codex's calls: `workspace-write` by
  default, under which a call without edit tools runs `read-only`, or
  `danger-full-access`. It is read at each Codex call. Set it to
  `danger-full-access` only when the session already runs in a sandbox
  container. Claude's calls take `CLAUDE_BUILD_PERMISSIONS` instead (see
  "The parts" in [build-guide.md](../implement-in-phases/build-guide.md)).

## No call starts another

Every call does its own work on the model the router chose. Claude's calls
get a fixed list of tools without the one for agents; a new Codex thread is
started with `--no-subagents` (codex-cli 0.179.0 has it), which its resumed
and forked steps keep.

## What a call costs

Each row of `models.json` holds list prices per million tokens: `price_in`
and `price_out`, and on a Codex row `price_cached_in` for cached input.

- **Claude** reports a call's cost itself and stops the call at its dollar
  cap. A premium row's call is charged to the weekly premium budget.
- **Codex** reports tokens alone, so the driver computes the cost from the
  row's prices. `codex exec` has no budget option, so its calls have no
  dollar cap.

Both tools report a session's running totals, so a call that resumes or
forks a session is charged the totals less those of the step it continues,
kept in that step's `session.json`. When those cannot be subtracted, the
call's tokens and cost are `unknown`.
