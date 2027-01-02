# AI coding plugins

Personal plugins for coding agents, for Claude Code and Codex. There is one plugin, `phased-delivery`. It plans a
change, builds it in small stages with headless agents, and checks and reviews each step, so that you get good code
with little supervision.

## Use

Ask your agent in your own words; it picks the skill:

| Ask it to | Skill |
| --- | --- |
| plan a feature, migration or other change of several steps | `plan-in-phases` |
| build the plan, or its next phase | `implement-in-phases` |
| assess how a plan's planning and build went | `assess-delivery` |
| audit a project's code quality | `audit-practice` |
| clean up a repository's comments and documentation | `curate-repository` |
| prune low-value or duplicate tests from a repository | `curate-tests` |

To start a skill yourself in Claude Code, type `/phased-delivery:<skill>`.

To make phased delivery the rule in a project, add this to its `CLAUDE.md` (Claude Code) or `AGENTS.md` (Codex):

```
Plan any change, one-file changes included, with the plan-in-phases skill
before writing code, and build phased plans only with the
implement-in-phases skill.
```

To have the session's direct edits and commits refused in a project, create `.sandbox/block-session-edits` in it;
delete the file to allow them again. This holds only where the agent cannot write to `.sandbox/`, as in a sandbox that
mounts it read-only.

## Install

The plugin can use Claude and Codex together. For that, install both CLIs and sign in to each (`claude auth login`,
`codex login --device-auth`). The AI coding sandbox installs the plugin itself.

### Claude Code

```
claude plugin marketplace add bryanwieg/ai-coding-plugins
claude plugin install phased-delivery@ai-coding-plugins
```

To try a local checkout instead:

```
claude --plugin-dir plugins/phased-delivery
```

### Codex

```
codex plugin marketplace add bryanwieg/ai-coding-plugins
codex plugin add phased-delivery@ai-coding-plugins
```

A session of either tool can plan and build; the model calls run on whichever
tool has quota.

Codex lists each skill as `phased-delivery:<skill>`. It runs a hook only after
you approve it, so approve the plugin's hooks when Codex asks; until
then the skills work, but the reminders and the checks are missing. An update
voids the approval. The plugin renews it for an unchanged hook when a Claude
Code session starts, or when you plan or build with it in Codex; a new or
changed hook asks again. To
update, refresh the marketplace and add the plugin again, then start a new
session:

```
codex plugin marketplace upgrade ai-coding-plugins
codex plugin add phased-delivery@ai-coding-plugins
```

More setup, all of it optional, is in [docs/](docs/index.md).
