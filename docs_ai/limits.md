# Known limits

## Test case gate

- The commit hook misses a Git subcommand held in a variable (`git $verb`, `$GIT commit`) and does not see what the
  repository's own Git hooks change. The check in CI is the final one.
- Codex voids a hook's approval when any file of the plugin changes (`trusted_content_hash`, seen in 0.180.0). The
  plugin renews it, when the hook's definition is unchanged, at the start of a Claude session and in an estimate or
  driver run inside a Codex session. A Codex session start cannot renew it, as its hook is voided too; until one of
  those runs, Codex sessions run without the hooks.
- The count trusts the commit trailers, which the commit's author writes.
- A change to the gate itself shows only in the pull request's diff.

## Assessment figures

- Other work done in the same session inside the plan's time windows is counted as the plan's.

## Building this plugin with itself

- A phase runs on the plugin as committed when the phase began, so its review inputs, `phase.md` included, do not show
  the phase's own changes to rendering.
