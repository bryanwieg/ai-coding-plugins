# The test case limit

The plugin limits how many new test cases a branch may add.

## The commit hook

While the plugin is enabled, its hook checks each `git commit` the agent runs, in every repository. To count the cases
of a repository with Python files it needs pytest, and pytest's collection runs that repository's `conftest.py` and
test modules with your environment. When the cases cannot be counted, the commit is refused.

The hook uses the pytest of the `python3` on `PATH`. To use another, set the environment variable
`PHASED_DELIVERY_PYTEST` to its command: an absolute path or a name on `PATH`, with any arguments.

## The CI step

The hook sees only the agent's own commits, so CI is the final check. In your own repository, add a step on pull
requests that runs the plugin's script on the full Git history. It exits 1 over the limit or on a high code finding:

```
python <plugin>/scripts/case-gate.py check --base <base commit> --head <head commit>
```

This repository's [workflow](../.github/workflows/tests.yml) is an example.
