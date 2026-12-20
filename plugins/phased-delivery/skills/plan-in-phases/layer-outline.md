# Level 2: phase outline directions

## Your layer

Write one phase's outline, the second of three layers: the phase brief and
its stages, each with kind, files, provides, uses, load facts, the outcome
tests and the answers to plan-check's needs lines. Level 1 settled the phase's
contracts and files in plan.json; level 3 writes each stage's goal, context,
behaviour, checks and the rest of its brief later, against the code as it is
then. Write none of those here. Read the code the phase's files and contracts name, since the
load facts you record are checked against it.

The phase's name, kind, contracts and files come from plan.json and are not
changed here; a stage uses them as given. When the outline needs one changed,
stop and ask under Output.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `outline`
- Phase: the phase's number, NN
- Plan folder: the plan folder's path
- Spec: the specification's path
- Design: the design document's path
- Conventions: the path of the repository's CONVENTIONS.md, present only when
  that file exists
- Size: on a quick run, the quick limits: the work phase has at most 3
  stages, in any order; plan-check refuses more
- Problems: the outline check's lines of the previous answer, on a retry, each followed by one JSON bullet per item
- Findings: the architecture review's `build` findings for this phase, on every outline call, the outline review's `now` findings on a revise, and the outline review findings marked `plan` and this outline's own file requests (type `files-request`) whose `files` a plan revise moved into this phase: give each such path to the stage that edits it, each followed by one JSON bullet per item

The outline call answers in two steps of one session. The draft, from the
lines above, returns `phase` and `stages`. When the routing candidates that
hold for the written outline are left unanswered by their stages' `answers`,
the driver marks the draft drafted and sends an items step: its input is the
line `- Step: items` after the layer, then an Items line listing each such
candidate as a `c` item, one JSON bullet each, with the `stage` it holds for
and the candidate's name as its `rule`. The items step returns the top-level
`answers` part, one `{stage, candidate, answer, reason}` per listed item, its
answer as under "Needs and answers"; the driver adds each to that stage's
`answers` and drops an entry naming a stage or candidate it did not list. It
may also return `phase` and `stages`, which then replace the draft. A draft
with no unanswered candidate gets no items step and is gated as it stands.

## Research for this layer

Research before you split the phase into stages. This layer reads one phase
to the unit: each function, class or block the phase changes, whole, and the
code it relies on.

Every turn re-reads the whole conversation, so each costs as much as
everything above it. Send the tool calls that do not need each other's output
in one message: every file the inputs already name, and every search whose
term you already know. Start a new turn only for a call whose input depends on
output you have not seen yet.

1. Open every path in the phase's `files`, list what it defines, and read whole
   each unit the phase changes.
2. For each of those units, find its references and read its call sites
   outside the phase's files: at most 10 per unit, one from each calling
   file before a second from any. What you find there is the stage's
   `relies_on` and the `semantics` it touches.
3. For `pattern`, look for code that does the same kind of work with the same
   called names: in the same file, then the same directory, then the
   repository. Write `null` only after all three.

A stage's kind sets what its load facts need read:

| Kind | Read |
| --- | --- |
| `skeleton` | the entry point that will reach the new files, and how an existing file of the same role is wired in (its imports and where it is registered) |
| `interfaces` | each caller of each contract: what it passes and what it does with the result |
| `internals` | the whole body the stage replaces or extends, and what each caller expects of it: return values, errors and order |
| `integration` | every reference to the path, option or format the stage retires, and the code that selects between old and new |
| `docs` | each documentation file beside the built code it describes |

What each field takes from the research:

- `assumptions`: `verified` only with a `path:line` you read in this session;
  anything else is `open`, with how and when it is checked.
- `load`: each `where` is a range you read, not a line a search returned.
- An `answers` entry of `keep`: its `reason` is exactly one of `one
  contract`, `atomic change` or `security boundary`, and the code you opened
  shows it.

The draft step does the research. The items step and a retry continue the
same session: use what you already read, and open only what the items or the
Problems lines name. On Findings, open what each finding cites first. On a
quick run no reviewer reads the outline after you.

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
  A `tests` stage is planned only for a test that layer-plan.md's rule for the
  phase's `tests` stage allows. It comes after the phase's `internals` stages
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
  lines and the lines of a documentation file not counted. Set
  `comments_only` `true` on a file in which the stage changes only comments,
  and leave it out otherwise; such a file and a documentation file carry no
  load (see "Load-free files" in [model-selection.md](model-selection.md)).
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
  of an outcome, `outcome` (`O<n>`).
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

**Needs and answers.** For each stage above tier 0, plan-check prints a
`needs` line per need above 0, naming the facts behind it (`01.2:
comprehension 1 from span 5 = 2 modules + 2 uses + format`), and finds the
routing candidates that hold. [model-selection.md](model-selection.md) holds
the needs and their items, and the lines and candidates; read it for the
meaning of each. The outline has no `kept` field: the driver lists the facts
as items when it prepares the stage, and the brief answers them. Answer the
candidates the check prints:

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
- An outcome of this phase with no `writes` entry, a `turns on` entry in a
  stage built before the one that writes the test, or a test name that is not
  `path::name`.
- A stage over weight 12, or two parallel stages that list the same file.

## Output

One JSON object matching the call's schema: `phase`, the phase brief, and
`stages`, each an `id` (NN.n) and its outline brief, from the draft;
`answers`, from the items step; or `questions`, each
with its options, a recommendation and why. The driver writes the files; edit
no file.

When the phase needs a file its `files` in plan.json do not list, return
`files_request` instead of `phase` and `stages`: each `{"path", "action",
"lines", "why"}`, the path, how the phase changes it (`create`, `edit` or
`delete`), the lines it adds or rewrites there (`under 30`, `30-150` or
`over 150`) and why the phase must change it. Never ask a question for it:
the driver lists the paths in the phase's files, then calls this outline
again with the requests among its Findings. Ask `questions` only for what the spec and
the design leave open.
