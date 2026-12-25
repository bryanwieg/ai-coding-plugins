# Agent guidance

## What this is

A marketplace of plugins for coding agents, for Claude Code and Codex. It holds one plugin, `phased-delivery`. The plugin
plans a change, builds it in small stages with headless agents, and checks and reviews each step.

Its purpose is good code with little supervision. Agents over-design, add text nobody needs and pass their own work, so
scripts enforce what can be computed, and agents do only what needs judgment. That is why the rules here exist.

You maintain the tool. Other agents run it, on any project and in any language: judge a change by what it does to them.

## Main parts

All under `plugins/phased-delivery/`:

- `skills/`, `shared-guidance/`: the instructions agents follow. They are the product, not documentation.
- `pd/`: the code: drivers, gates, model routing, measuring. Its layers are listed in `pd/__init__.py`.
- `scripts/`, `hooks/`: thin entry points into `pd/`.
- `models.json`: the models the router may pick.
- `tests/`: the tests.

## Where to look

- `CONVENTIONS.md`: the standing rules and the reason for each. Read it before you plan, change or review.
- The code, for how something works. No document describes it.
- `docs_ai/index.md`: decisions with their reasons, outside limits and known traps.
- `README.md` and `docs/` are for people. Do not use them as a reference; read the code.

## Writing code: high priority

Before you write or review code, read two sections of
`plugins/phased-delivery/skills/implement-in-phases/stage-builder.md`: "Build within the measured limits" and "Write it the
way the phase review measures it". They are this project's code practice, and they apply outside a plan too. Above all:

- Reuse first: this codebase, then the standard library, then an installed dependency. Write new code only for the rest.
- Add no abstraction, option, fallback or retry that no requirement asks for.
- Keep functions and files within the measured limits, and keep the layers of `pd/`.
- Fix a bug once, at its root, after checking every caller.
- Comment only what the code cannot say.

## Do

- Make the smallest change that meets the request, and reuse what exists.
- Stop and ask the user when a change turns into a redesign.
- Edit a guide as carefully as code: agents follow it literally.
- Work on a branch, and run the tests before you commit:
  `python -m pytest -q -n auto -p no:cacheprovider plugins/phased-delivery/tests`
- Raise `version` in `.claude-plugin/plugin.json` of the plugin in every pull request that changes it. Installs are kept
  per version.
- Keep notes, plans and to-do lists in `.ai-scratchpad/`.

## Do not

- Push, open a pull request or merge without the user's yes.
- Run the skills from this checkout. Use the installed plugin; a merged change works only once that version is installed.
- Commit anything in `.ai-scratchpad/`.
- Reword or remove a rule in `CONVENTIONS.md`. You may add one marked `proposed`; the user approves it.
- Add a line here unless an agent cannot find it in the code and would get wrong without it. This file is loaded in every
  session, so every line costs tokens each time.
