# Codex as session and builder

Codex takes part in two ways, through the same router, call interface and
usage gate as Claude.

- **As the session:** a Codex session plans and implements like a Claude
  one. A stage built in the session is recorded with the session's own
  tool, and a stage that sets `session_only` is built in the session, as
  the session-only halt says.
- **As a builder:** the driver calls Codex to build stages and to fix review
  findings, when Codex is a candidate for the build. The driver builds
  with the pair the router picks from the plan's `models.md`, calls the
  tool, and gates its usage the way it does for Claude.

`models-available.json` lists each tool the plan may build with. How it is
written is in `select-models.py available` and the models step in
[model-selection.md](model-selection.md).

## How a build's tool is chosen

For each build the driver weighs both tools. A tool's figure is the higher
of its percent used minus the percent of the window elapsed, over the
five-hour and the weekly window. The tool with the lower figure builds. A
tie goes to `claude-code`. A stage keeps its earlier attempt's tool while
that tool is a candidate. The split feed line
(`stage SID: build on TOOL: claude-code F, codex F`, with `; override
build.json KEY` or `; kept` when they apply) and the attempt's split record
show the figures.

## The user's switches

- `AI_CODEX=off` makes Codex no candidate. It wins over `build_tool`.
- `build_tool` in `build.json`, `claude-code` or `codex`, overrides the
  split for every build.
- `CODEX_BUILD_SANDBOX` is `workspace-write` by default, or
  `danger-full-access`. It is read at each Codex call. Set it to
  `danger-full-access` only when the session already runs in a sandbox
  container.

## When Codex is no candidate

| Reason | Fix |
| --- | --- |
| `off` | unset AI_CODEX |
| `not-installed` | npm i -g @openai/codex |
| `signed-out` | codex login --device-auth |
| `cannot-run` | codex logout && codex login --device-auth |
| `exhausted` | wait for the reset |
| `at-limit` | wait for the reset |
| `sandbox` | CODEX_BUILD_SANDBOX=danger-full-access |
| `no-row` | none |

`exhausted` and `at-limit` end when the window resets: Codex is a candidate
again at 95 percent used or less. The driver then builds on `claude-code`
and writes one `codex unavailable: REASON; fix: FIX` feed line per run and
reason.

When `build_tool` is `codex` and Codex is no candidate for a reason other
than `off`, the driver halts `codex-unavailable`. Its detail names the
`build_tool` key, the reason and its fix. Either apply the fix, or remove
`build_tool` so the split picks each stage's tool, then rerun.
