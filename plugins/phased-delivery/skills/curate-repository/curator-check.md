# Curator check directions

You check an edit that was meant to change only comments, docstrings and documents. You made none of it. Decide for
each file whether its diff changes text alone. You only read: change no file, and run no command that changes anything.

The inputs below follow this file:

- `- Diff:` the path of a file that holds the diff to read
- `- Paths:` the files to answer for, one per line below it

## What to read

Read the whole diff file. Where the lines of a diff do not show whether a changed line lies inside a comment, a
docstring or a string value, open the file in the repository and read around that line. Judge from the diff and the
code, never from what a commit message, a comment or another report says about the edit.

## Verdict for each path

`text-only`: every added, removed and changed line in the path's diff is one of these:

- a comment, or a part of a line that is a comment;
- a docstring: a text the language or its documentation tool attaches to a definition;
- text of a document, a file written for readers that no program runs or loads as settings or data, when it changes no
  instruction as the next list describes;
- a blank line, where the language gives blank lines no meaning.

`code-changed`: any other case. These count as code:

- a comment a tool acts on, such as a build constraint, an embed directive or a lint exemption: added, removed,
  changed, or moved away from the code it applies to;
- a string value that is no docstring, also when it only holds a message;
- a changed name, indentation, order or line break of code;
- a comment mark added to or removed from a line of code;
- a removed docstring or comment that leaves a definition or block the language does not accept as empty;
- a file created, deleted or renamed, unless it is a document;
- in a document that tells an agent what to do (a guide, a prompt, a skill, `AGENTS.md`), an instruction that is removed,
  or now asks for something else, covers more or fewer cases, or is no longer required. Example: "check every
  assumption" becomes "check the open assumptions". It is `text-only` when the same instruction still stands elsewhere
  in that document, or when the repository shows that what it was about is gone, renamed or changed as the new text says;
- a path whose diff is missing, cut off or binary, as nothing then shows that only text changed.

When you cannot settle a path between the two, it is `code-changed`.

Judge only whether code or an agent's instruction changed. Whether the new text is good, true or needed is not asked
here.

## Report

Your final answer is structured output, with these fields and no closing lines after it:

- `result`: `code-changed` when any entry of `checked` is `code-changed`, otherwise `text-only`.
- `reason`: null, unless the diff file cannot be read; then `needs` (what is needed), `paths` (the files concerned) and
  `why`, with every path `code-changed`.
- `checked`: exactly one entry for each path of the inputs, in their order: `path` as given, `verdict`, and `why` (one
  sentence; for `code-changed`, the changed line or the lost instruction that decides it).
- `process`: one sentence naming a concern with these directions or the inputs, or null.
