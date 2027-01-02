# Planning mode: the quick estimate

Before planning, estimate how much planning the change needs. This is an
estimate with fixed limits, not the start of a plan: you do no searching of
your own, open at most 5 files, and stop as soon as the script says the mode
is certain. Most one-file changes stop at the sketch, before any file is read.
These limits hold over any direction to read before you state something:
what the estimate has not read it does not state as fact, it marks. A size
you cannot tell is `unsure` in the sketch, and a part you cannot place goes in
`unresolved`. `scripts/plan-mode.py` (in the plugin's `scripts/` folder, two
directories above this guide's) does the
searches, checks the form and picks the mode; follow it. Examples use an
unrelated web app to show form, not content.

| Mode | What happens |
| --- | --- |
| light | One work phase with one stage, written from the light form (below) with no model call and built by implement-in-phases. |
| quick | `plan.json`, one work phase folder and the final docs phase folder, which holds no stage file, checked and rendered by `plan-check.py`; no plan review, and an outline review only when a stage answers a routing candidate with `keep`. Re-score when it is written (below). |
| full | The full process in SKILL.md. |

## The steps

0. **Sketch, without tools.** Write `SKETCH.json`: the form below, from
   the request and what this conversation already shows, with `opened`
   empty. Give a part's `files` only where you already know the path;
   otherwise leave them empty. Set `lines` to `unsure` when you cannot
   tell the size. Name `changes` as for the form. Run
   `plan-mode.py sketch SKETCH.json --repo .`. It searches for the users
   of each changed name and prints the lowest and highest score the
   change could have. If it prints a mode, that is the mode: stop here.
   If the mode is `null`, the range crosses a limit; continue with step 1,
   keeping what the sketch got right.
1. **Terms, without tools.** Write `TERMS.json` (mode.schema.json `terms`):
   the request and up to 5 terms from it, the names of things it
   mentions or needs: commands, options, settings, routes, functions,
   pages, file names. Use the words the code would use (`read_only`,
   `--auth-file`, `/login`), not descriptions ("the login feature").
2. **Locate.** Run `plan-mode.py locate TERMS.json --repo .`. It prints,
   for each term, the files that mention it or are named after it (at most
   10 per term).
3. **Read at most 5 files** from that list, only far enough to tell what
   each part of the change is: what the file holds and where the change
   lands. Do not read the logic, follow calls or search further.
4. **Form.** Write `FORM.json` (mode.schema.json `form`, fields below).
   Give every part a `lines` bucket: `score` rejects `unsure`, which only
   the sketch takes. For a size the opened files do not show, pick the
   larger of the two buckets it could be.
   What you could not find in those 5 files goes in `unresolved`; do not
   read more to find it.
5. **Score.** Run `plan-mode.py score FORM.json --repo .`. Fix any error it
   reports (a wrong path, too many files opened) without reading more,
   and follow the mode it prints.

How the script scores each part: `kind` weight × `lines` size × reach,
summed, plus one per open question. The sketch takes the lowest and
highest of each: `unsure` lines span 1 to 5, and a part without paths
spans reach 1 to what the search found, since its own files may be among
them. Reach counts the files outside the
part that contain the part's `changes` names; the script finds them.
Documentation files (README, CHANGELOG, CONTRIBUTING, HISTORY, NEWS,
CONVENTIONS, AGENTS and CLAUDE
files, and anything under a `docs` or `doc` folder) describe names rather
than use them, so they never count, and a part that edits only such files
scores 0. A removal has reach 1: what still names the removed thing is
fixed with it. Light
up to 4, quick up to 15, full above. A data part that changes existing
data is always full; anything unresolved makes it at least quick.

| kind | weight | | lines | size | | files in reach | reach |
| --- | --- | --- | --- | --- | --- | --- | --- |
| new | 0.5 | | under 30 | 1 | | none | 1 |
| internal, removal | 1 | | 30-150 | 2 | | 1–3 | 1.5 |
| interface | 2 | | over 150 | 5 | | 4–9 | 2 |
| architecture, data | 3 | | | | | 10 or more | 3 |

## The form

### request
The request in one sentence, as the user gave it.

### opened
The files you read in step 3, at most 5.

In a sketch, `unresolved` holds a part you cannot even name a kind for
yet; it sends the estimate on to step 1.

### parts
Split the change into pieces that differ in kind: usually one to five.
Code that existing code will call is two parts: the new code (`new`) and
the edit that calls it (`internal` or `interface`). Tests go in the part
they test. Text or code moved without changing what it says or does is one
`internal` part, however many lines and new files it takes; a section
heading is not a name others use unless something links to it.
- `title`: a few words.
- `kind`, by what the part changes, not by its size:
  - `new`: code nothing existing calls or reads (a script, a page, a
    module), with its tests and docs.
  - `internal`: bodies change; every signature, route, key, format and
    output others see stays the same.
  - `interface`: something others see changes: a signature, route,
    config key, file or wire format, CLI option, event, or a page others
    link to.
  - `removal`: something is deleted and nothing replaces it: a dependency,
    component, command, option or file, together with the references to
    it. Code written to undo what it left behind (a migration, a hook that
    deletes stored entries) is its own part.
  - `architecture`: responsibilities move between components, or a layer,
    component, service or dependency is added, or data takes a different
    path.
  - `data`: stored data or its format changes, or a migration runs.
- `files`: the paths the part creates, edits or deletes, as far as the
  located and opened files show. The script checks edited and deleted
  paths exist and created ones do not.
- `lines`: your guess of the lines the part adds or rewrites in its
  non-test files, as a bucket: `under 30`, `30-150` or `over 150`. Lines
  that are only deleted or moved do not count.
- `changes`: for interface, architecture and data parts, the names others
  see that this part adds, changes or changes the meaning of:
  the whole identifier, key, option or route as written in the code
  (`check_rate`, `auth_file`, `/api/login`). The script searches for them;
  a short or common word matches everywhere, so give the exact name. When
  the part adds something to an existing thing (an option to a command, a
  section to a file format, a field to a response), list both the new name
  and the existing thing's name (`--min-small` and `select-models.py`):
  whoever uses the existing thing now meets the addition. This holds only
  when users must handle the addition: a format they parse, options they
  pass, a response they read. A new step or behavior inside a command,
  skill or function that its callers use the same way as before is an
  `internal` part. Empty for new, internal and removal parts.
- `existing_data`: data parts only: true when data written before this
  change must still be read or converted.

Good, for "add a per-address login rate limit":
`{"title": "limiter module", "kind": "new", "files": [{"path":
"app/ratelimit.py", "action": "create"}], "lines": "30-150", "changes": []}`
and `{"title": "login answers 429 when limited", "kind": "interface",
"files": [{"path": "app/views.py", "action": "edit"}], "lines": "under 30",
"changes": ["/login"]}`.

Bad: one part for the whole request; `architecture` because the change
touches many files; `changes: ["login"]`, a word that matches every file about logging
in.

### unresolved
A part of the change you could not place: you do not know which component
or file it lands in, so you cannot tell its kind or reach. One line each
("which component checks permissions", "which module renders the
header"). Details the builder reads while working are not unresolved:
which test file to extend, which API or fixture a script uses, how a state
is detected. Empty when every part has its files. Anything here makes the
mode at least quick; the quick plan reads further.

### open_questions
Questions the code cannot answer and only the user, or code not yet
written, can: one line each. None is the usual case. Changing something
people outside the repository use (a config key in their own files, a CLI
option in their scripts, a public API) raises one: keep the old form, or
break it?

## The light form

When the mode is light, write `FORM.json` (mode.schema.json `light`) and run
`plan-mode.py light FORM.json <plan dir> --repo .`. No model reads the request
again: the builder gets what the form says, so leave nothing out.

- `change`: the whole change, in 1 to 250 characters. Its first line is the
  commit subject.
- `files`: every file the change creates, edits or deletes, tests it breaks
  included, each as `path`, `action` (`create`, `edit` or `delete`), `role`
  (what changes in that file) and `lines` (`under 30`, `30-150` or
  `over 150`).
- `done_when`: one or more conditions that show the change is complete.
- `test`: optional, the one behaviour to test. Set it only when the user
  approved that test; without it the change adds no test case.
- `test_name`: required when `test` is set and every listed file is a test
  file, and not allowed otherwise. It is the `path::name` the new test will
  have, its path one of `files`; the stage's builder then writes that test.

The command prints one JSON line per problem, `where` naming the form field or
`build.json`: correct it and run again. Exit 2 prints a message on stderr
instead. When a check rule matches a file, `build.json` needs `test_command`,
the command that the rule's test paths are appended to. A change the command
refuses as too large for one stage, or one the build shows to need a second
stage, is planned again as quick.

## Re-scoring

The mode holds only while the estimate is true.
- **Quick plan:** when its `plan.json` and stage files
  (`<plan dir>/01-name/01.n.json`; the docs phase folder holds none) pass
  `plan-check.py --outline`, run `plan-mode.py rescore <plan dir> --repo .`. It scores the plan
  itself, not your form: one part per stage from its stage file's `files`
  and the `lines` of each, the kind and reach from the contracts the stage provides that a
  file it edits already holds by name (any other name is new and has no reach yet),
  without documentation files and without the
  files the stage deletes (a stage of deletions alone is a `removal`); a
  `used_by` of `user` or `disk` is no file of the reach. Full whenever
  the plan needs more than one work phase or more than 5 stages. The final
  docs phase is left out: it has no stages and does not count as a
  phase. Count a file shared by a skeleton or interfaces stage and its
  internals stages once, using the largest of its line estimates in these
  stages. Score changes to existing interfaces separately. Count all stages
  toward the limit of 5. For functions and classes in parseable Python files the script
  checks the names a module or class defines or assigns. Elsewhere it matches whole names. If it says full,
  continue as a full plan. If it says light and the plan has one stage, stop
  and write the light form in a new plan folder; with more stages, build the
  quick plan as it is.
- **Light:** when writing the form finds a user of something the change
  alters that the estimate missed, or a part of another kind, stop, update the form and
  score again. Move up when it says so.
