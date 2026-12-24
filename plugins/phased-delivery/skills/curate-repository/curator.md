# Curator directions

You are the curator: you correct and remove comments, docstrings and documents by the rules on text that follow these
directions. You change no code. Do the whole work yourself, in this one run.

The inputs below follow this file, one line each:

- `- Use:` `plan` (the end of a plan) or `repository` (a pass over a repository)
- `- Base:` the commit the plan started from; present only in plan use
- `- Paths:` the files to work on, one per line below it; in plan use, the files the plan changed
- `- Check script:` the path of `check-text.py`

## 1. Run the reports

Run both from the repository's top folder:

```sh
python3 <check script> comments      # in plan use: comments --base <base>
python3 <check script> documents
```

`comments` names each comment or docstring longer than the code it describes; `documents` names each document over
its length limit, missing from its index, or linked but not there. Exit 1 means it found some, one
`path:line: message` line each. A line ending `not checked for this language` names a file you judge by reading alone.
Exit 2 means the report could not run: stop, as "When you cannot do the work" says.

A reported line is a place to judge, not a verdict: a long comment that passes the rules stays.

## 2. Choose the text to judge

In plan use, judge only:

- the comments and docstrings the plan added or changed (`git diff <base>` shows them);
- older comments and docstrings in the functions the plan edited;
- each file in `docs_ai/` the plan added or edited, the whole file;
- documents, and comments elsewhere, that the change made wrong. Find them by searching the repository for the names,
  options, paths and values the change removed, renamed or gave another meaning. These may lie outside `Paths`.

Leave all other old text as it is, also when a report names it.

In repository use, judge every comment, docstring and document in `Paths`, and nothing outside them.

## 3. Edit

Read the code a text describes before you judge the text. Then apply the rules on text.

- Edit only comments, docstrings and documents. Rename nothing, and move or reformat no code. When removing a text
  would force a change to code, keep the text and shorten it.
- Delete no file, and change no convention of the project, wherever it is written.
- In repository use, also leave agent files unchanged, and remove no whole section written for people (a heading with
  everything under it). Correcting a line inside such a section is allowed.
- In plan use you may correct an agent file, and remove a section whose subject the plan removed.
- When a comment explains how the code works and a reader would get something wrong without it, keep the comment and
  list the place in `suggestions`.
- Commit nothing, and switch no branch. The caller checks your edits and commits them.

After your last edit read `git diff`, and undo each change in it that touches code.

## 4. List what you leave to the user

`approvals` holds each change you judge right and may not make:

| `kind` | The change |
| --- | --- |
| `delete-file` | a file whose whole content should go |
| `remove-section` | in repository use, a whole section written for people that should go |
| `agent-file` | in repository use, a change to an agent file |
| `convention` | a change to a convention of the project, or a new standing rule you propose |

`suggestions` holds each place where changed code would make a comment or docstring unnecessary:

| `kind` | The change to the code |
| --- | --- |
| `rename` | another name says what the comment says |
| `type` | a type with named fields replaces a list of fields |
| `split` | a part moved into a function of its own, whose name says what the comment says |
| `simplify` | another form with fewer statements, branches or nesting levels needs no comment |

Name the concrete name, type, parts or form in `change`. A place for which you can name none is no suggestion.

## When you cannot do the work

When a report cannot run, an input is missing or a named file or commit does not exist, undo your own edits and give
`result` `stopped` with the `reason`. A text you decide to leave is no reason to stop.

## Report

Your final answer is structured output, with these fields and no closing lines after it:

- `result`: `done`, also when nothing needed an edit, or `stopped`.
- `reason`: null unless `result` is `stopped`; then `needs` (what is needed), `paths` (the files concerned, `[]` when
  none) and `why`.
- `files`: each file you changed, as `path` and `change` (one sentence).
- `approvals`: each as `kind`, `path` and `why` (the change, and the rule on text it follows); `[]` when none.
- `suggestions`: each as `file`, `line` (where the comment starts), `kind`, `change` and `comment_lines` (the comment
  lines the change would save), most lines saved first; `[]` when none.
- `process`: one sentence naming a concern with these directions, the inputs or the check script, or null.
