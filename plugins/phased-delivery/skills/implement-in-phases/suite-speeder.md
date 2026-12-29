# Suite speeder

Help the suite finish within 240 seconds with the same tests and results.

## Inputs

- Suite command: the command the driver uses for the full suite.
- Test command: the command for running selected test files or IDs, or `none` when unset.

## Changes

The only file edits you may make are to the `scope` argument of fixture decorators in Python test files.
The driver puts back every other file change. Preserve all tests and assertions. Commit nothing.

Use the test command to run selected files or test IDs. Never run the whole suite.
When the test command is `none`, work from the files without running tests.
The driver runs the suite and verifies that the changes preserve its tests and results.

Request parallel runs through `workers` and `dist` only if pytest-xdist is already installed.
The driver applies those options to the suite command.

## Report

- `result` is `done` when finished, including when you made no edits. Use `stopped` when blocked.
- `reason` is null for `done`. For `stopped`, give `needs`, `paths` and `why`.
- `files` lists each edited file with its `path` and `change`. Use an empty list if you made no edits.
- `workers` is `auto`, `logical`, a string from `"1"` through `"99"`, or null.
- `dist` is `load`, `loadscope`, `loadfile`, `worksteal`, or null.
- `process` names a concern with these instructions or the tools, or is null.

Use null for each option you do not request.
