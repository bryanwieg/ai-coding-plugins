# Builders in another tool

When the session is not Codex and Codex is on (see below), stages may be
built there with `scripts/codex-build.sh`. Codex runs on its own plan, so
this spares the session's quota, and Codex models follow a brief closely
when it is narrow. How much goes to Codex depends on both tools' usage.

The Codex path stays deprecated: Codex is not subscribed to and cannot be
tested (the plugin-rewrite design's decision 3, user, 2026-12-03), and
`models.json` has no Codex rows. So no `models-available-codex.json` or
`models-codex.md` is written at plan time, and every stage and review is
built in the session. The rest of this file is kept as reference for when
Codex returns.

## Codex availability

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
  scripts, no Codex routing rule, nothing routed to Codex; the phase runs as it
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
  with the selector. All routing rules and ceilings apply unchanged. When
  Codex is off, write neither.

## The routing rule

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
| on pace (0) or no data (3) | narrow stages (weight 2 or less, comprehension and context needs 0) to Codex | build in session |
| ahead of pace (1) | stages with weight 4 or less, comprehension and context needs at most 1, to Codex | build in session |
| nearly out (2) | every build stage **and** the phase review to Codex | decided when Codex returns |

Width caps what goes to Codex until Claude is nearly out, because Codex
models lose track across many files and much data; only when
the session cannot continue does sparing its quota outweigh that.

- A stage goes to Codex only when `models-codex.md` has a candidate for
  its needs; otherwise it is built in the session.
- Codex builds use the pair `route --role build` prints for
  `models-available-codex.json` with the stage's needs, with no cap; a
  Codex review uses `route --role review` on it, through `scripts/codex-build.sh` with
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
- Without `models-codex.md`, which plans no longer write, none of this
  applies: every stage and the review are built in the session.
- When the level changes during a phase, record it in the phase's Notes
  with both scripts' output lines.
