# Outline format

A phase's outline, level 2 of a phased plan: the phase brief and its stages,
what each field settles, the failures found in outlines before, and the rule
each finding type of an outline's review checks.

## What to settle

Settle the phase brief first, then each stage in build order.

**The phase brief** (`phase`): `role`, `why` and `how` in one or two sentences each; `before` and
`after` as things the user can inspect, at most 6 sentences each; `assumptions`
checked against the code, each `verified` with its `path:line` or `open` with
how and when it is checked; `test_budget`, the project's own when it sets one,
else about a minute for one stage's tests and a few minutes for the suite, with
tests that are slow by nature marked; and `notes`, empty at this layer.

**Each stage**, numbered NN.1 upward, with these fields of its brief:

- `revision`: `1`. `title`: a few words.
- `kind`: the stage's level: `skeleton` (files, wiring, inactive until
  integration), `interfaces` (every contract as a signature with a mock body),
  `internals` (the real logic of one area), `tests` (the tests the
  specification or design requires: see below), `integration` (switches the
  work on and retires the old path) or `docs`, or adjacent levels joined by
  `+` (`skeleton+interfaces`); `tests` is never joined with `+`. A work phase
  with two or more internals stages that share work opens with one
  `skeleton+interfaces` stage covering the whole phase, so every contract has
  its signature and mock body before any logic is written. Internals stages
  share work when one uses a contract another stage of the phase provides, or
  two of them list the same file. When none does, write no opening stage:
  there is no signature for it to lay down, and plan-check's `layers` error
  does not fire. Then one `internals` stage per module or area,
  an `integration` stage when the phase switches something on, `docs` in the
  docs phase only.
  A `tests` stage is planned only for a test the specification or design
  names as a deliverable of one of three kinds: checks moved into the test
  suite from elsewhere, tests for code that already exists, or a test the
  user asked for by name; never for the phase's own new code. It comes after the phase's `internals` stages
  and before its `integration` stage, so the tests exist before the stage
  that retires what they replace; it is never in a docs phase. It lists only
  test files, needs no `provides`, and does not count as an `internals` stage
  for the opening stage. plan-check reports `tests-file` (a listed file that
  is not a test file), `tests-order` (ordered after an `integration` stage of
  its phase) and `tests-phase` (in a docs phase) at the stage.
- `order`: `first`, `after NN.n` or `parallel with NN.n`; order a stage after
  the stage it depends on, not after the previous one by habit.
- `files`: every path the stage changes, with `action`, `role` and `lines`
  (`under 30`, `30-150` or `over 150`) as the phase's `files` in plan.json
  give them: the code lines the stage adds or rewrites in the file, comment
  lines, the lines of a documentation file and lines moved unchanged from
  another file not counted. Set
  `comments_only` `true` on a file in which the stage changes only comments,
  and leave it out otherwise; such a file and a documentation file (`.md`,
  `.rst`, `.txt`) carry no load: each counts as no edited file, no module and
  no change lines in the stage's needs.
  Stages that run in parallel share no file. A stage weighs 0.5, 2 or 5
  per edited file by its `lines` (half that for a created or deleted file) and
  may not pass 12; an internals stage adds up to about 100-300 changed lines.
- `provides`: each contract the stage builds that another stage, existing code
  or the user uses, once by name, with `kind` (`function`, `class`, `route`,
  `format`, `config`, `error`, `event`, `cli`, `test-helper` or `other`, which
  also needs `other_reason`), `shape`, the exact outside view such as a typed
  signature or a route's inputs and every status, and `used_by`, which names
  only users outside the plan's stages (existing non-test files, `user` or
  `disk`).
  A `shape` is at most 200 characters for a function, class, error,
  test-helper or other, 300 for a config, event or cli, 400 for a format
  and 500 for a route; plan-check counts them, and a longer shape describes
  internals.
  One contract per name, and no two stages provide the same name. In a phase with an opening stage, that stage
  provides every contract of plan.json's phase entry that a later stage uses,
  with mock bodies, and a later stage keeps each signature. A stage providing a
  contract whose `used_by` names a file that a later phase's `files` in
  plan.json list, in another module than the stage's own, has a `skeleton` or
  `interfaces` level in its `kind`: plan-check reports `interfaces-first`
  otherwise.
- `uses`: the names of contracts the stage relies on, each provided by an
  earlier stage or listed in plan.json's `existing`.
- `tests`: `[]` for every kind but `tests`. Builders write no tests, and the
  gate fails a build that adds a test function; a phase's tests are written
  after its stages. A `tests` stage lists one entry per test it writes:
  `test` (`path::name`), `kind`, `action` `writes`, `proves` and, for a test
  of an outcome, `outcome` (`O<n>`). The `tests` stages of a phase that are
  unbuilt or reopened may together declare at most 2 `writes`; `test_limit` in
  build.json can only lower this, and plan-check reports `tests-limit` at the
  phase's `phase.json` otherwise.
- `load`: the facts each stage's needs are computed from, all six fields,
  recorded from the code you read:
  `pattern` (`{"where": "path:line-line", "shows": "..."}` for the existing
  code the change copies, or `null` only when you searched and found none near
  enough), `choices` (`algorithm`, `data_structure`, both or `[]`), `relies_on`
  (each `{"where", "shows", "fact"}` about code outside the stage's files that
  must stay true), `semantics` (each of `concurrency`, `ordering`, `format`,
  `trust_boundary`, `secrets` and `permissions` the change touches),
  `after_run` (`true` when a step depends on what a run shows) and `retires`
  (each path, option, format, contract or behaviour the stage removes that
  code, a command or a user depends on, and each existing contract whose
  signature the stage changes; never a comment, a heading or wording that
  describes one). Each citation is checked against the file: a `shows` is one run of words
  copied exactly from the cited lines, never a paraphrase or two passages
  joined, so cite lines you read.

**Needs and answers.** The driver computes each stage's needs from its
`files`, contracts and `load` facts, and finds the routing candidates that
hold. The outline has no `kept` field: the driver lists the facts as items
when it prepares the stage, and the brief answers them. A candidate that holds
is listed in the items step, as an item naming its stage and the model step it
holds at. Answer each candidate listed:

- `answers`: `{"candidate": "top-step", "answer": "keep", "reason": "one
  contract"}` for a stage that holds the `top-step` candidate. `answer` is
  `split` (the stage is split in this outline, each part dropping a step and
  keeping its own contract and test), or `keep` with `reason` exactly one of
  `one contract`, `atomic change` or `security boundary`, and no other text.
- Small stages: a stage is small when every load-carrying file is `under 30`
  (documentation and comments-only files count nothing). Merge a small stage
  into the stage it shares a file, a module or a provided contract with, and
  combine small stages with no overlap within 3 load-carrying files in fewer
  than 3 modules. A scaffold stage is exempt, and `layers` does not count a
  small stage.
- Change the stage when the answer is `split`: the answers are checked
  against the stage as written. An entry
  naming a fact or candidate that no longer holds is ignored, so a revise may
  leave it.

**Revise and retry.** On `Problems`, fix each line at its file and stage and
change nothing else. On `Findings`, settle each architecture `build` finding
in the outline's stages (it is on the first call too), and on a revise change
what each outline `now` finding's recommendation names, then re-answer any
needs line or candidate the change moved. Raise a stage's `revision` only when
its brief was already built.

## Known failures

Each of these has failed an outline before; check the answer against each.

- A plan.json decision id (`D<n>`) of a decision whose `phases` lists neither
  this phase nor `all`: the phase's files do not define it, so the reader
  cannot look it up. Say what the decision settles in words instead.
- A failure of jumping to code: a `shape`, `files` role, `provides` entry or
  `load` fact that holds a function body, an expression, a statement order or
  a private helper, or a stage that begins logic before the contracts exist.
  Write the outside view only; level 3 and the builder write the rest.
- Writing a whole module in one stage instead of interfaces first, then
  internals per module: a stage of kind `internals` or `skeleton+internals`
  that provides a module's contracts and builds their logic together, or one
  `internals` stage spanning two modules that share no contract. The opening
  `skeleton+interfaces` stage provides every contract with mock bodies, and
  each later `internals` stage replaces the mocks of one module.
- Inventing an opening stage for internals stages that share no work: edits
  cut into "mock bodies" and "logic" when no other stage uses what the first
  lays down. Keep them as separate `internals` stages with no opening stage.
- Defaulting `pattern` to `null` without searching the repository for code of
  the same kind. A `null` that plan-check's `load-pattern` warning contradicts
  warns on a crossing stage for nothing.
- A failure of splitting one behaviour over several stages, or one contract over
  several `provides` names, so that no one stage's test shows it, or so that
  a stage's contract is half of what its users need.
- A failure of padding uses: a name in `uses` that the stage's files never call, or in
  `provides` that nothing outside the stage uses. Each raises the stage's span
  and its needs.
- Ignoring the needs lines: no `answers` entry for a candidate that holds, or
  a `keep` answer whose reason is not exactly one of `one contract`, `atomic
  change` or `security boundary`.
- Dropping a load fact to lower a need: a `relies_on`, `semantics` entry,
  `after_run` or `retires` that the stage's work shows and the outline leaves
  out. The outline review reads the code against them.
- A `tests` entry in a stage of another kind than `tests`, or a `tests`
  stage's outcome test without its `outcome` id.
- A stage over weight 12, or two parallel stages that list the same file.

## Rules per finding type

Each finding type an outline is reviewed for checks one rule: stated here, or
named where it stands above.

- `keep-wrong`: "Needs and answers" above.
- `load-fact-wrong`: the `load` field above and the known failures on
  `pattern` and on dropping a load fact.
- `layering`: the `kind` field above and the known failures on writing a
  whole module in one stage and on inventing an opening stage.
- `padding-uses`: the known failure of padding uses.
- `contract-conflict`: one name has one shape across the phase's stages, and
  a contract leaves nothing undecided that other stages or code see.
- `contradicts-code`: every `provides` shape, `files` entry and `uses` name
  is true about the code and follows the pattern the code uses for that kind
  of interface.
- `outcome-untestable`: each outcome of the phase is delivered by a stage
  whose files hold its entry point; and the `tests` field above.
- `order-wrong`: the `order` field above; and the repository is coherent
  after every stage: every name a file uses exists and the existing tests
  pass.
- `tests-stage`: the `kind` field's rule for a `tests` stage above.
- `over-specified`: the known failure of jumping to code.
