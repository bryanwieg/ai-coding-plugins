# Plan format

plan.json, level 1 of a phased plan: what each field settles, the failures
found in plans before, and the rule each finding type of a plan's review
checks.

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
  What the documentation says is no outcome, even when the spec lists it as
  one: write none for it and name no outcome's `phase` as the docs phase.
  The docs phase covers documentation without an outcome.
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

## Rules per finding type

Each finding type a plan is reviewed for checks one rule: stated here, or
named where it stands above.

- `approach-fails`: each phase's approach meets every spec goal and success
  item, as the spec and the code show.
- `simpler-approach`: no way with fewer phases, files or components meets the
  same requirements with existing code or tools.
- `trust-boundary`: data from outside the code's control is checked where it
  enters, and a security design (auth, secrets, permissions) leaves no flaw
  an attacker could use.
- `requirement-uncovered`: every spec requirement, design decision and
  success item is reached by an outcome, a contract or the files of a phase.
- `departure-unrecorded`: the `decisions` field above.
- `contract-conflict`: a shared interface, format, route or key has one
  description in every phase that names it, and a phase's `provides` leaves
  nothing undecided that other phases or code see.
- `contradicts-code`: every `existing` entry, `files` path and contract
  `shape` is true about the code and follows the pattern the code uses for
  that kind of interface.
- `outcome-untestable`: the `outcomes` field above and the known failure on
  outcomes.
- `order-wrong`: the `depends_on` and order rule under `phases` above.
- `layering`: the known failure of writing a whole module in one stage.
- `over-specified`: the known failure of jumping to code.
