# Known limits

## Test case gate

- The commit hook misses a Git subcommand held in a variable (`git $verb`, `$GIT commit`) and does not see what the
  repository's own Git hooks change. The check in CI is the final one.
- The hook has refused a commit in a real Claude Code session. It has not been tried in a Codex session.
- The count trusts the commit trailers, which the commit's author writes.
- A change to the gate itself shows only in the pull request's diff.

## Assessment figures

- Other work done in the same session inside the plan's time windows is counted as the plan's.
