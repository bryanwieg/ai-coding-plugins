# Packaging

- Codex reads the same `.claude-plugin` marketplace and manifests as Claude Code, so one copy serves both. Add a
  `.codex-plugin/plugin.json` only when a plugin must differ in Codex.
- Run `claude plugin validate .` before you commit a change to a manifest or the marketplace.
