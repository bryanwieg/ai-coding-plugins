# Level 1: plan directions

## Your layer

Write plan.json, format 3, the first of three layers: the outcomes, the
decisions that span phases, the existing interfaces, and the phases with each
phase's contracts and files. Level 2 writes each phase's stages and level 3
each stage's brief, later and against the code as it is then, so write no
stage, kind, test, behaviour or load fact here. `plan-check.py` accepts format
2 and 3 and reports any other as the one format error; in format 3 its
pushback problems are errors.

The plan names a thing only if something outside the stage that builds it uses
it: another phase, existing code, the user or a file on disk. Those are given
exactly. Internals (private functions, branches, statement order) appear
nowhere, and no string holds code; names, signatures, routes and literal values
in backticks are fine.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `plan`
- Plan folder: the plan folder's path
- Spec: the specification's path
- Design: the design document's path
- Conventions: the path of the repository's CONVENTIONS.md, present only when
  that file exists
- Size: on a quick run, the quick limits: at most one work phase before the
  docs phase; plan-check refuses more
- Problems: the plan-check lines of the previous answer, on a retry, each followed by one JSON bullet per item
- Findings: on a revise, the architecture review's `now` findings, or the outline review's findings marked `plan`, or an outline's file request the driver could not list itself (type `files-request`, its `evidence` why the phase needs the path): each names in `files` a path no phase lists; add it to the `files` of the phase that edits it (the driver's gate checks it), each followed by one JSON bullet per item

The plan call answers in two steps of one session. The draft, from the lines
above, returns `plan`. When the driver finds readers for that draft, it marks
the draft drafted and sends an items step: its input is the line
`- Step: items` after the layer, then an Items line listing the reader items it
stored in plan.json's `readers`, one JSON bullet each: a tracked test file
(`file`) that imports a non-test file of phase `phase`. The items step returns
`reader_answers`, answering every listed item once as `{id, verdict, reason,
command, file}`: `affected` with `file` the item's own file, when the phase's
change reaches that test, or `not_affected` with an empty `file`; `command` is
empty and `reason` says why. With no item listed, `reader_answers` is `[]`. It
may also return `plan`, which then replaces the draft. The driver adds an
`affected` file to its phase's `files` as `edit`, `under 30`. A draft with no
readers gets no items step and is gated as it stands.

## Research for this layer

Research before you write a phase; do not draft a field and check it
afterwards. This layer reads wide and stops at the signature: every interface
the change touches and who uses it, and no function body.

Every turn re-reads the whole conversation, so each costs as much as
everything above it. Send the tool calls that do not need each other's output
in one message: every file the inputs already name, and every search whose
term you already know. Start a new turn only for a call whose input depends on
output you have not seen yet.

1. Read the spec and the design in full.
2. For each component, command, file or name they mention, find where it is
   defined by search and list what that file defines.
3. For each interface the change alters or relies on, open its definition,
   read its signature and docstring, and find its references. The files that
   use it are the candidates for a phase's `files` and for `existing`.
4. Read a body only when a requirement depends on what it does (an order, a
   format it writes, an error it raises), and then read that function whole.

What each field takes from the research:

- `existing`: write an entry with its definition open. `shape` is copied from
  the signature and `path:line` is that line.
- `files`: list a path to edit or delete only after you opened it, and take
  `lines` from the part of it the change rewrites.
- `provides`: before writing a new contract's `shape`, search for an existing
  interface of the same kind and read it; its entry in `existing` shows you
  did.
- `decisions`: when a decision rests on how the code works now, its `reason`
  names the `path:line`.
- `reader_answers`, in the items step: open each listed test file at its
  import and at one test that uses it before you answer, and name that line
  in `reason`.

A field that depends on code you have not opened is not written from the
spec's description of that code: open it, or, when the code cannot settle it,
return `questions`. Every later layer builds on this one, so a guess here
costs a revise of each.

The draft step does the research. The items step and a retry continue the
same session: use what you already read, and open only what the items or the
Problems lines name. On Findings, open what each finding cites first. On a
quick run no reviewer reads the plan after you.

## What to settle

Settle each field in the order below, from the spec and the code you read.

- `format`: `3`.
- `description`, `goal`, `why`: a few words naming the plan, then one or two
  sentences each on what exists when every phase is built and what that is for.
- `size`: `verdict` (`quick` or `full`) and `evidence` (its total and one line
  per part) as `scripts/plan-mode.py score` printed in the session's estimate;
  copy them, do not recompute. The driver sets `verdict` to the run's size.
- `outcomes`, `id` O1.. in order. Each has `title`, `observable` (what a user
  can do or see afterwards, through which entry point, with the concrete values
  that show it; at most 3 sentences), `how_to_check` (the command or request
  and what its result must contain; never the name of a test to write), `sources` (`doc`, `section`
  and `quote` copied exactly from the spec or design) and `phase`: the work
  phase whose stages deliver the outcome. Good: "six failed logins from
  one address within 60 s get HTTP 429 on the sixth", checked by a test client
  posting six times. Bad: "rate limiting works well". An outcome you cannot
  write a check for means the goal is not understood: ask under Output.
- `decisions`, `id` D1.. in order: `text`, `reason` and `phases` (numbers or
  `all`) for each decision that spans phases. A departure from the spec or
  design adds `departs_from` (`doc`, `section`, `quote`) and `user_answer`:
  `given` when the user agreed in the grill, `assumed` when none could be asked.
- `existing`: every interface already in the repository that a phase relies on,
  once: `kind`, `name`, `shape` (the exact outside view) and `path`
  (`path:line`; the file must exist). No private helper, no entry nothing uses,
  and no name a stage builds. Include each repository type or helper a
  contract's `shape` names or a stage will import: the build gate lets a stage
  import only modules the plan names, and plan-check warns (`existing-type`)
  for a repository type in a shape that `existing` does not list.
- `docs`: the paths of the spec and the design.
- `phases`, in build order: `phase` (01..), `dir` (`NN-short-name`, lower case,
  digits and hyphens), `name`, `kind` and `depends_on`.
  - A work phase is one responsibility: a component, a data format or a
    user-facing behaviour, independent of the other phases where it can be.
    `depends_on` lists every earlier phase whose contracts its stages use, and
    only those; the order puts each phase after what it depends on, and each
    phase leaves the repository in a state the user can inspect. Once a phase
    is outlined, the driver resets its `depends_on` from its stages' `uses`.
  - A work phase pays its own prepare, review, passes and suite, so it holds
    work worth that. Once the phases are outlined, the full `plan-check.py`
    reports `small-phase` for a work phase whose stages' `files`, estimated by
    their `lines` bucket, come to under 150 non-test lines when the plan has
    another work phase; judge it now from the phase's `files`, and put such
    items into one phase.
  - A work phase has `provides`: each contract (`kind`, `name`, `shape`,
    `used_by`) that a stage of another phase uses, plus those the outcomes
    need. `kind` is one of function, class, route, format, config, error,
    event, cli, test-helper or other (`other` also needs `other_reason`);
    `shape` is the exact outside view, such as a full typed signature for a
    function or class, or method, path, inputs and every status for a route;
    `used_by` names only users outside the plan's stages: existing non-test
    files, `user` or `disk`. A `shape` is at most 200 characters for a
    function, class, error, test-helper or other, 300 for a config, event or
    cli, 400 for a format and 500 for a route; plan-check counts them (up to
    a tenth over only warns), and a longer shape describes internals. One contract per `name`, and no two phases
    provide the same name. List a contract by the name its providing stage
    will use. Another phase's stage using a contract the phase does not list
    is a `phase-contracts` problem.
  - A work phase has `files`: each `path` the phase creates, edits or deletes,
    with `action` and `lines` (`under 30`, `30-150` or `over 150`, the
    code lines the phase adds or rewrites in it, comment lines and the lines
    of a documentation file not counted). Every file must exist for an edit
    or delete; a test file is listed like any other.
  - A work phase plans a `tests` stage (level 2 settles its kind and order)
    only when the specification or design names tests as a deliverable of
    one of three kinds: checks moved into the test suite from elsewhere,
    tests for code that already exists, or a test the user asked for by name.
    The phase lists those test files in its `files`. A phase never gets a
    `tests` stage for its own new code, and a plan never assigns tests to the
    phase's test step: the test step stays optional and writes only what it
    chooses.
  - The last phase, and only the last, is kind `docs`: it updates or removes
    the documentation the change made stale and lists every work phase in
    `depends_on`. `plan-check.py` rejects a plan without it. Documentation
    files are READMEs, changelogs and docs pages; prompt and skill files that
    are the product are work, not docs, so a phase that edits them is a work
    phase.

For each existing interface a new contract resembles, read the code and copy
its pattern: its naming, argument order and error form. Put the existing one
in `existing` and give the new contract the same shape of signature, rather
than inventing one.

## Known failures

Each of these has failed a plan before; check the answer against each.

- A failure of jumping to code: a `shape`, `files` entry or decision that holds a function
  body, an expression, a statement order or a private helper. Write the outside
  view only; level 3 and the builder write the rest.
- Writing a whole module in one stage instead of interfaces first, then
  internals per module: at this level, a phase whose contracts and files give
  one module's interface and logic as a single piece of work. List the phase's
  contracts so a stage can provide them as mock bodies first, with the logic
  of each module left to a later stage; a phase with two or more modules
  spans several internals stages.
- Inventing a contract where existing code already has a pattern for that kind
  of interface; read it and match it.
- Splitting one responsibility into several phases to reach a count, or padding
  `provides` with a contract no other phase or outcome uses.
- An outcome with no phase, or with a phase whose outline cannot reach its
  entry point; an outcome whose check cannot be run.
- A quote that is not in the document word for word; a departure from the spec
  recorded without `user_answer`.

## Output

One JSON object matching the call's schema: `plan`, the whole plan.json, from
the draft; `reader_answers`, from the items step; or
`questions`, each with its options, a recommendation and why, when the spec
leaves a choice open. The driver writes the files; edit no file.
