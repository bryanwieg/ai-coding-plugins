# Level 3: stage brief directions

## Your layer

Write one stage's full brief from its outline, against the code as it is now.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `brief`
- Phase: the phase's number, NN
- Stage: the stage's id, NN.n
- Plan folder: the plan folder's path
- Plan slice: one line of JSON with the plan's `goal` and `why`, this phase's
  entry in plan.json in full, the decisions that list this phase or `all`, the
  phase's outcomes, `existing`, and each other phase's number, name, kind,
  `depends_on` and `provides`
- Stage outline: the stage's outline brief as one line of JSON
- Phase brief: the phase's brief from `phase.json` as one line of JSON
- Other stages: one JSON bullet per other stage of the phase, with its `id`,
  `title`, `kind`, `order`, `files`, `provides` and `uses`
- Not built yet: an earlier stage of the phase that has no commit, with the files
  it creates, edits or deletes and the contracts of the outline's `uses` it
  provides; one line per stage, in build order
- Stage file: the stage's outline file, which the brief replaces
- Conventions: the path of the repository's CONVENTIONS.md, present only when
  that file exists
- Items: the stage's items to answer, one JSON bullet per item (`id`, `kind`,
  `evidence`, `rule`, `file`, and `covered_by` on a `k` item with a file once
  the brief has `checks`)
- Plan-check problems: the plan-check lines of the previous answer, on a retry, each followed by one JSON bullet per item

Read plan.json or a stage file only for what the slice, outline and stage lines lack.

The brief call answers in two steps of one session. The draft, from the lines
above, returns `brief`. The driver writes it over the outline and lists its
items: those of the Items line plus those your draft adds (a load fact, a
check rule a new file matches, a routing candidate that now holds), numbered
after the listed ones of their kind. When there are any, it marks the draft
drafted and sends an items step: its input is the line `- Step: items` after
the layer, then an Items line listing every item of the draft, listed and
added, one JSON bullet each. The items step returns the top-level
`item_answers` part, answering them as under "Load and item answers". It may
also return `brief`, which then replaces the draft; an item that brief adds
beyond the list is left unanswered and fails the gate. A draft with no items
gets no items step and is gated with `item_answers` `[]`.

A retry returns the whole `brief` again, and the items step follows as for a
draft. The one exception: when every Plan-check problem names an item (its
`kind` starts with `item-`), return `item_answers` alone, holding only the
answers you change. The driver keeps the brief that failed and replaces those
answers in it by `id`.

## Research for this layer

Research before you write the brief. This layer reads one stage to the line,
as the code is now. Earlier phases may have been built since the outline was
written, so nothing the outline says about the code counts as read here.

Every brief of a phase is written before the phase's first stage is built, and
the stages are then built in order. So what a `Not built yet` stage creates is
missing now, and what it edits has its old form. That is expected: it is no
question and no drift to correct. Take it as that stage's entry under Other
stages says it will be, and write the brief for the code this stage will find.

Every turn re-reads the whole conversation, so each costs as much as
everything above it. Send the tool calls that do not need each other's output
in one message: every file the inputs already name, and every search whose
term you already know. Start a new turn only for a call whose input depends on
output you have not seen yet.

1. Open every path in the stage's `files` and read whole each unit the stage
   changes. A file a `Not built yet` stage creates has nothing to read yet.
2. Open each `load` citation and the definition of each contract in `uses`;
   for one a `Not built yet` stage provides, its `provides` entry is the
   definition.
   Check which contracts the behaviour and each project rule require across module boundaries.
   If one is missing from the outline and the plan's `existing`, name it and its defining file in
   a question under Output before writing the brief.
   Where the code no longer says what the outline recorded, correct `load`.
3. Read what the stage's own `kind` and `load` in the `- Stage outline:` line
   name: each `pattern`, `relies_on` and `retires` citation. For each unit
   the stage changes, find its references and read the call sites in files
   its `relies_on` does not already cite, at most 10 per unit.
4. Search the test files for each output text, stored value and rule the stage
   changes. A test whose expected value the change makes wrong belongs in the
   stage's `files`: request it with `files_request` when it is not there.
5. For `checks`, open the test file and find each test by name before you
   name it in a command.

What each field takes from the research:

- `code_read`: only ranges you read in this session, the ones the outline
  already cites included.
- `behaviour`: a `given` or `then` about what the code does today comes from
  a line you read.
- An item answered `kept`: its `reason` names the line that keeps the fact
  true.

The builder works from the brief alone, so it holds no fact about code you
have not opened: open it, or return `questions`. The draft step does the
research; the items step and a retry continue the same session and open only
what the items or the Plan-check problems name.

## What to settle

The stage file holds the outline's brief. Read the code its `files`, `uses`
and `load` name as it is now, then write
the whole brief in this field order: `revision`, `title`, `kind`, `order`,
`provides`, `uses`, `goal`, `context`, `behaviour`,
`external_inputs`, `tests`, `done_when`, `checks`, `out_of_scope`, `load`;
omit the stored `files`, `answers` and `item_answers` from `brief`.
The items step returns `item_answers` at the top level. The driver copies `files` from the outline, and `kind` when
it is left out.

**Kept unchanged:** `revision`, `title`, `kind`, `order`, `provides`,
`uses` and `tests` (`[]`, or the entries of a `tests` stage). A change to one of these is a
contract or structure change; stop and ask under Output.

**Written here**, each as follows:

- `goal`: one sentence, at most 250 characters.
- `context`: `builds_on` for each earlier stage's contract the stage uses;
  `code_read`, at most 8 entries, each a `where` that exists now with `shows`
  words that appear on those lines; `design`, at most 4 quotes copied exactly.
- `behaviour`: at most 8 items of `given`, `when`, `then` and `target`, each a
  rule a test could check; keep to four items unless a fifth is new behaviour.
- `external_inputs`: only trust boundaries this stage checks; `[]` otherwise.
- `tests`: `[]` for every kind but `tests`. Builders write no tests, and the
  gate fails a build that adds a test function; a phase's tests are written
  after its stages. A `tests` stage keeps the outline's entries, one per test
  it writes. List an existing test file among the stage's files only when the stage's
  change breaks a test in it, for the builder to repair.
- `done_when`: at most 6 observable properties, following the stage's kind
  below.
- `checks`: commands that exist in the project, run from the repository root,
  selecting existing tests of the code the stage changes (`file::test` or a
  test file), never the suite. Cite where each existing check is defined in `code_read`.
  A stage whose kind includes `internals` and that creates or edits a load-carrying file of
  30 lines or more needs a check that runs code it changes. Documentation and comments-only
  changes carry no load. When no existing test covers the change, give a command that
  calls the new code and fails on a wrong result. Build its input as an existing test
  of the same module or a caller does, cited in `code_read`, so the code accepts it, and let it depend on
  nothing of the machine: no sign-in, user setting or network. A check that words are
  gone from a document also checks that each rule name the text must keep is there.
  Reserve `[]` for other stages that have no check.
  A `tests` stage's checks run the tests its entries list that pass at that
  stage, and the phase's `integration` stage's checks run each test it lists
  in `unrun_tests` with reason `passes_after_integration`.
- `unrun_tests`: only when plan-check's `script-tests-removed` or
  `script-tests` problem names a test file that the stage neither edits nor
  can run: one `{"test": path, "reason"}` per file, after `checks`. `reason`
  is `names_another_file` (you read the test and its mention is of another
  file or thing with the same name), `cannot_run_on_gate_host` (the test
  needs an operating system or a program this host lacks, and stays correct
  after the stage) or `passes_after_integration` (a test of a `tests` stage
  that passes only after the phase's `integration` stage, whose `checks` run
  it). A test the stage's change breaks goes in `files`, never
  here. Leave the field out otherwise.
- `out_of_scope`: at most 5 things beside the stage's files it must not change.

**Done when, by kind:**

- `skeleton`: the files exist and are wired, the project builds, existing
  tests pass, behaviour is unchanged, the harness drives the real entry point.
- `interfaces`: the flow traces end to end through mock bodies returning fixed
  data, the contracts are in the code, existing tests pass.
- `skeleton+interfaces`: both of the above for the whole phase; mock bodies
  only, no logic.
- `internals`: the mocks it replaces are gone, the existing tests its
  checks run pass, the contracts are unchanged.
- `integration`: the new path is the only path, the old one is gone or kept
  with a reason, each outcome of the phase can be observed through its entry
  point, the phase suite passes within its budget.
- `tests`: each test its `tests` entries list exists in its file, and no
  non-test file changed; a test that passes only after integration is listed
  in `unrun_tests`.
- `docs`: the documentation files match the built code, with no stale text.

**Load and item answers.** The full brief can change the facts the outline
was answered on. Re-read `load` against the code: fix a `where` that moved,
add a fact the behaviour now shows, drop one that no longer holds. Then, in the items
step, answer every item it lists once, by its `id`, in `item_answers`. An answer is
`{"id", "verdict", "reason", "command", "file"}`, all strings, with a
non-empty `reason`. The verdict follows the item's kind (the letter of its
`id`):

- `k` (a declared load fact): the items step lists, in the item's
  `covered_by`, the commands of your `checks` that cover its `file` (the
  driver computes them: a command covers a file when it names the file or a
  test file of the file's module). With a command there, answer
  `covered_by_check` with one of them, copied exactly, in `command`. With
  `covered_by` empty or absent, answer `kept`, with a reason that says why the
  fact stays; never judge coverage yourself. To have a fact covered, return
  `brief` with a `checks` command that names a test file of that module.
- `t` (a check rule that matches a stage file): `in_checks`, with the `checks`
  command that runs what the rule asks in `command`.
- `c` (a `top-step` candidate that holds): `keep` with one of `one contract`,
  `atomic change` or `security boundary` whose definition in keep-reasons.md
  the code meets, or `fact dropped` carried out in
  `load`. Never answer `split`: the stage structure is fixed, so a stage that
  wants a split goes to a question. No free-text keep.
- `p` (a test the stage writes, with what it proves): `covers` when the brief's
  `behaviour` items make the test check everything that text says, else
  `narrower`, which fails the gate: widen `behaviour` in `brief` and answer `covers`.

`command` is empty unless the verdict is `covered_by_check` or `in_checks`,
and `file` is empty. Answer an item once: an item
left out, answered twice or named by an unknown `id` fails the gate, and the
error quotes the `id`. A fact or rule the brief adds takes the next `id` of
its kind after the listed ones, as the gate's error quotes it.

**Retry.** On `Plan-check problems`, fix each line at its field and change
nothing else.

## Known failures

Each of these has failed a brief before; check the answer against each.

- A plan.json decision id (`D<n>`) of a decision whose `phases` lists neither
  this phase nor `all`: the phase's files do not define it, so the reader
  cannot look it up. Say what the decision settles in words instead.
- A failure of jumping to code: a `behaviour` item, `shape` or `done_when` that
  gives a loop, a statement order or a private helper instead of what a test
  observes; or a stage that writes logic in an `interfaces` or `skeleton`
  stage.
- Writing a whole module in one stage instead of interfaces first, then
  internals per module: a brief for an `internals` stage whose behaviour
  builds a second module's contracts, or whose `files` the outline gave to
  another stage.
- A failure of padding uses: a `builds_on` entry for a contract the files
  never call, or a `code_read` entry no behaviour relies on.
- A failure of ignoring the needs lines: a listed item `id` left out, answered
  twice or unknown, a reason that restates the fact, a verdict that is not one
  of its kind's, or a `split` answer.
- Quoting from memory: a `code_read` `where` or `shows` copied from the
  outline without reading the file now, or a `design` quote that is a
  paraphrase.
- Planning tests, for every kind but `tests`: any entry in `tests`, a
  behaviour or "Done when" item that asks for a new test, or a `checks`
  command that runs the whole suite or names a test that does not exist yet.
  For a `tests` stage, a `checks` command that runs the whole suite.

## Output

One JSON object matching the call's schema: `brief`, the stage's whole
brief; or `questions`, each with its options, a recommendation and why. The
driver writes the stage file; edit no file.

When the stage must change a repository file its `files` do not list, return
`files_request` instead, in either step: each `{"path", "action", "lines",
"why"}`, the path, how the stage changes it (`create`, `edit` or `delete`), the
lines it adds or rewrites there (`under 30`, `30-150` or `over 150`) and why
the stage must change it. Never ask a question for it: the driver lists the
file in the stage and its phase and calls you again, with the request among the
Plan-check problems. A request takes one of the brief's three tries, so ask for
every such file at once.
