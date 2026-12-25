---
name: curate-repository
description: "Correct and remove the comments, docstrings and documents of a whole repository on a new branch, in small commits, without changing code and without pushing; end with the changes that need the user's approval and suggestions for clearer code. Use when the user asks to clean up, curate or prune a repository's comments or documentation."
---

# Curate repository

A curator agent edits the text and you check and commit it. You edit no code, build no suggestion and never push.

`<plugin>` below is this skill's folder two levels up.

## 1. Start

The repository's tree must be clean: when `git status --porcelain` prints anything, tell the user and stop.

In a new temporary folder outside the repository (`mktemp -d`), list the models your own tool, Claude or Codex, offers
now in `models-available.json`, in the format of [model-selection.md](../plan-in-phases/model-selection.md),
`select-models.py available` included. Never write it from memory. Then pick the two agents:

```sh
python3 <plugin>/scripts/select-models.py route <temporary folder>/models-available.json \
  --tool claude-code|codex --role curator
```

and the same with `--role curator-check`. When a command fails, report its message and stop.

Create the branch `curate-<YYYY-MM-DD>` (today, UTC; add `-2`, `-3` and so on when it exists) and switch to it.

## 2. Curate

Work on the files of `git ls-files`, without vendored and generated ones. Leave out too the files the project's agent
files or conventions call its product and not its documentation, such as prompts and guides that agents follow.

Make one group of each top-level folder's files and one of the files at the top. Split a group of more than 250,000
bytes by its subfolders, and a subfolder still over that into lists of files. Groups that together stay within the
limit may be joined. Finish this step and the next for one group before you start the next.

Start an agent of your session on the `curator` pick's `model` and `effort`, in the repository's top folder. Tell it to
read these files whole and follow them, then give it its inputs:

- `<plugin>/skills/curate-repository/curator.md`
- `<plugin>/shared-guidance/text-rules.md`
- `<plugin>/shared-guidance/reading.md`

```
- Use: repository
- Paths:
<the files, one per line>
- Check script: <plugin>/scripts/check-text.py
```

Ask it to end with its report as one JSON object. On `stopped`, or when it gives no report, restore the tree to the
last commit, tell the user its `reason` and go to step 4.

## 3. Check and commit

The changed files are those `git status --porcelain` lists. Undo each change to a file outside the group, to an agent
file (such as `AGENTS.md` or `CLAUDE.md`) or to the project's conventions file, and each deletion. List each undone
agent-file or conventions change among the approvals. Then run:

```sh
python3 <plugin>/scripts/check-text.py unchanged
```

- A `path:line: message` line (exit 1): the file's code differs. Undo its edit.
- `path: not checked for this language` (also at exit 0): check the file the second way, below.
- Exit 2: report the message, restore the tree and go to step 4.

The second way, for all the files not checked:

1. Run the project's tests, when it has any, as its instructions say. When they fail, undo the edits of these files.
2. Write their diff to a file in the temporary folder (`git diff HEAD -- <files>`, after `git add -N` for a new file).
3. Start a second agent on the `curator-check` pick, never the curator itself. Tell it to read
   `<plugin>/skills/curate-repository/curator-check.md` and `<plugin>/shared-guidance/reading.md` whole and follow
   them, with the inputs `- Diff: <that file>` and `- Paths:` with the files, one per line, and to end with its report
   as one JSON object.
4. An edit stands only when the report has a null `reason` and exactly one `checked` entry for its path, with the
   verdict `text-only`. Undo every other one.

Then commit what stands, in small commits: one for each folder or topic. After a commit, the tree holds only edits
not yet committed. Do not push.

## 4. Report

Save the report to

```
${XDG_CONFIG_HOME:-~/.config}/phased-delivery/assessments/<repo>/curate-<YYYY-MM-DD>.md
```

where `<repo>` is the basename of the repository's top folder; if the file exists, use `-2`, `-3` and so on before
`.md`. It holds, from all curator reports:

- the approvals: each change left to the user, with its kind, path and reason;
- the clearer-code suggestions: file, line, kind, change and comment lines saved, most lines saved first;
- the files left out as the project's product, with the line that calls them so;
- the check used for each edited file: the script, or the tests and the second agent; name the edits you undid and
  why, and say when the project has no tests.

Delete the temporary folder. Tell the user the branch, its number of commits, the report's path, the approvals and the
suggestions that save the most lines. An approved change and a picked suggestion are later, normal changes.
