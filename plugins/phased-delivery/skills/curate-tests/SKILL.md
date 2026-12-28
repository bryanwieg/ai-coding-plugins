---
name: curate-tests
description: "Judge the existing tests of a repository, in any language, and delete the whole tests that have no value, catch no real bug or duplicate a test that stays, with what they leave unused, on a new branch, committed locally once the project's suite passes, without pushing. Use when the user asks to clean up, curate, prune or reduce a repository's tests."
---

# Curate tests

`curate-tests.py` has the tests judged and deletes the ones that fail; you prepare the branch, remove what the
deletions left unused, run the project's suite and commit. You change no test that stays and no code that is not test
code, restore no test to make the suite pass, and never push.

`<plugin>` below is this skill's folder two levels up.

## 1. Start

The repository's tree must be clean: when `git status --porcelain` prints anything, tell the user and stop.

In a new temporary folder outside the repository (`mktemp -d`), list the models your own tool, Claude or Codex, offers
now in `models-available.json`, in the format of [model-selection.md](../plan-in-phases/model-selection.md),
`select-models.py available` included. Never write it from memory.

Find the command of the project's whole test suite in its agent files, its settings and its CI. From these, list the
tracked test files that the suite or CI starts and the command would not find by path. It finds a file under a `test/`
or `tests/` folder, or named `test_*`, `*_test.*`, `*.test.*` or `conftest.py`.

Create the branch `curate-tests-<YYYY-MM-DD>` (today, UTC; add `-2`, `-3` and so on when it exists) and switch to it.

## 2. Curate

Run, as a background command, since it makes one model call per 40,000 bytes of test files and may wait for a tool's
usage limit to reset:

```sh
python3 <plugin>/scripts/curate-tests.py --repo <repository> --available <temporary folder>/models-available.json \
  -- <the listed files, relative to the repository's top folder>
```

At exit 2, tell the user its message and stop. Otherwise keep its report, which it prints to stdout.

## 3. Remove what is left unused

When the report lists no removed test, go to step 4.

Look in the test files the command changed, and in the test helper files that these or the files it deleted use
(`git show HEAD:<path>` prints a deleted one). Remove:

- each import, helper, fixture or constant that was used before the deletions and that nothing uses now;
- each file the deletions left with no test, when no other file uses it.

Find these with the project's own linter or compiler where it has one, else by a search of the whole repository for the
name. A setup file, or a fixture that applies to tests that do not name it, counts as used. Repeat until a pass finds
nothing, as each removal can leave more unused.

## 4. Check and commit

Run the project's suite.

- It passes: commit the files changed or deleted in steps 2 and 3 and no others, one commit for each folder that holds
  any. Do not push.
- It fails, or you found no suite to run: commit nothing and leave the removals in the tree.

## 5. Report

Delete the temporary folder you made; keep the folder of the call records. Give the user the command's report whole: each
test removed, each removal refused and each file not judged, with its reason, and where the call records are. Add what
you removed as unused, the suite's command and result, the branch and its number of commits. When nothing was committed
because the suite failed or was not found, say so, with the failing tests, and that the removals are uncommitted on the
branch.
