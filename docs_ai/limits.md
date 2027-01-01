# Known limits

## Test case gate

- The commit hook misses a Git subcommand held in a variable (`git $verb`, `$GIT commit`) and does not see what the
  repository's own Git hooks change. The check in CI is the final one.
- Codex skips a hook until the user trusts it, and again when an update changes its definition. The estimate and the
  drivers warn of it; a Codex session that runs none of them does not, and `codex exec` gives no warning of its own.
- The count trusts the commit trailers, which the commit's author writes.
- A change to the gate itself shows only in the pull request's diff.

## Assessment figures

- Other work done in the same session inside the plan's time windows is counted as the plan's.

## Building this plugin with itself

- A phase runs on the plugin as committed when the phase began, so its review inputs, `phase.md` included, do not show
  the phase's own changes to rendering.
