# Setup

Each part is optional.

## Let Claude's status line report usage

The plugin chooses between Claude and Codex by how much of each plan's quota is left. It can read Claude's from the
status line too, once the status line saves its data. The data needs a paid Claude subscription. The AI coding sandbox
sets this up when you have no status line of your own.

In `~/.claude/settings.json`, set `statusLine` to `{"type": "command", "command": ...}` with this command as a JSON
string, its quotes escaped:

```sh
d="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"; t="$d/claude-usage.json.$$"; find "$d" -maxdepth 1 -name 'claude-usage.json.*' -mmin +1 -delete 2>/dev/null; cat > "$t"; if grep -q '"rate_limits"' "$t"; then mv "$t" "$d/claude-usage.json"; else rm -f "$t"; fi
```

To keep a status line of your own, run its command, reading `< "$t"`, right after `cat > "$t";`.

## Let the agent choose subagent models

Some tools let a subagent use another model only when you ask for it. To ask, add this to the project's `AGENTS.md` or
`CLAUDE.md`:

```
Use phased-delivery model selection to choose subagent models.
```

Without it, subagents use the session's model. When your account lacks a model that the tool lists, say so there too,
for example "Fable is not available on this account".

## Give Claude builders your other plugins

Claude builders run with your other plugins off. To keep some on, name them in the environment variable
`CLAUDE_BUILD_PLUGINS`, separated by commas or spaces, each as `name@marketplace`.

## Measure Go code

Put `go` on `PATH`.
