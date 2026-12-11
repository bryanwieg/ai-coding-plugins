# Level 3: stage brief directions

## Your layer

Write one stage's full brief from its outline, against the code as it is now.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `brief`
- Phase: the phase's number, NN
- Stage: the stage's id, NN.n
- Plan folder: the plan folder's path
- Stage file: the stage's outline file, which the brief replaces
- Items: the stage's items to answer, one JSON bullet per item (`id`, `kind`,
  `evidence`, `rule`, `file`)
- Plan-check problems: the plan-check lines of the previous answer, on a retry, each followed by one JSON bullet per item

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

## What to settle

The stage file holds the outline's brief. Read the code its `files`, `uses`
and `load` name as it is now, since earlier stages have changed it, then write
the whole brief in this field order: `revision`, `title`, `kind`, `order`,
`provides`, `uses`, `goal`, `context`, `behaviour`,
`external_inputs`, `tests`, `done_when`, `checks`, `out_of_scope`, `load`;
the items step returns `item_answers`. The driver copies `files` from the outline, and `kind` when
it is left out.

**Kept unchanged:** `revision`, `title`, `kind`, `order`, `provides`,
`uses` and each outcome entry of `tests`. A change to one of these is a
contract or structure change; stop and ask under Output.

**Written here**, each as follows:

- `goal`: one sentence, at most 250 characters.
- `context`: `builds_on` for each earlier stage's contract the stage uses;
  `code_read`, at most 8 entries, each a `where` that exists now with `shows`
  words that appear on those lines; `design`, at most 4 quotes copied exactly.
- `behaviour`: at most 8 items of `given`, `when`, `then` and `target`, each a
  rule a test could check; keep to four items unless a fifth is new behaviour.
- `external_inputs`: only trust boundaries this stage checks; `[]` otherwise.
- `tests`: the outcome entries as given, plus the stage's other tests under
  these rules: an integration test only for a contract or trust boundary no
  outcome test exercises; a unit test only with a `why_unit` that a
  run-through cannot reach the cases cheaply. Each test is `path::name` and
  states what it proves. Pin each spec number the stage's behaviour holds in
  one test. Tests are deterministic: no real clocks, randomness, sleeps or
  outside services, polling with a timeout instead of sleeping. The stage's
  tests fit the phase's `test_budget`, which defaults to about a minute for
  one stage's tests (see [layer-outline.md](layer-outline.md)).
- `done_when`: at most 6 observable properties, following the stage's kind
  below.
- `checks`: commands that exist in the project, run from the repository root,
  selecting the tests the stage writes or turns on (`file::test`), never the
  suite; cite where each is defined in `code_read`.
- `out_of_scope`: at most 5 things beside the stage's files it must not change.

**Done when, by kind:**

- `skeleton`: the files exist and are wired, the project builds, existing
  tests pass, behaviour is unchanged, the harness drives the real entry point.
- `interfaces`: the flow traces end to end through mock bodies returning fixed
  data, the contracts are in the code, every outcome test is written and runs,
  marked expected-fail where the mocks cannot produce the outcome. Say such a
  test "fails until stage N" (the stage that turns it on), not which
  assertion fails: an earlier check in the flow can fail first.
- `skeleton+interfaces`: both of the above for the whole phase; mock bodies
  only, no logic.
- `internals`: the mocks it replaces are gone, its outcome tests have their
  expected-fail marks removed and pass, its other tests pass, the contracts
  are unchanged.
- `integration`: the new path is the only path, the old one is gone or kept
  with a reason, every outcome test of the phase passes with no expected-fail
  mark, the phase suite passes within its budget.
- `docs`: the documentation files match the built code, with no stale text.

**Load and item answers.** The full brief can change the facts the outline
was answered on. Re-read `load` against the code: fix a `where` that moved,
add a fact the behaviour now shows, drop one that no longer holds. Then, in the items
step, answer every item it lists once, by its `id`, in `item_answers`. An answer is
`{"id", "verdict", "reason", "command", "file"}`, all strings, with a
non-empty `reason`. The verdict follows the item's kind (the letter of its
`id`):

- `k` (a declared load fact): `covered_by_check` when a command of your
  `checks` already runs a test of the relied-on `file`, with that command in
  `command`; else `kept`, with a reason that says why the fact stays.
- `t` (a check rule that matches a stage file): `in_checks`, with the `checks`
  command that runs what the rule asks in `command`.
- `c` (a routing candidate that holds): `pattern found` or `fact dropped`,
  carried out in `load`, or `keep` with a reason naming the contract or file
  that ties the parts. Never answer `split`: the stage structure is fixed, so
  a candidate that wants a split is `keep` with its reason, and the problem
  goes to a question.
- `r` (a file outside the stage that reads a name the stage changes or
  retires): `affected` when the change reaches the reader, with `file` a
  file in the stage's `files` that handles it, or `plan-gap` when none
  does, which halts the run for a plan change; else `not_affected`, with a
  reason.

`command` is empty unless the verdict is `covered_by_check` or `in_checks`,
and `file` is empty unless it is `affected`. Answer an item once: an item
left out, answered twice or named by an unknown `id` fails the gate, and the
error quotes the `id`. A fact or rule the brief adds takes the next `id` of
its kind after the listed ones, as the gate's error quotes it.

**Retry.** On `Plan-check problems`, fix each line at its field and change
nothing else.

## Known failures

Each of these has failed a brief before; check the answer against each.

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
- Planning tests that prove pieces run: a unit test for wiring or a
  pass-through, an outcome test dropped from `tests`, a `checks` command that
  runs the whole suite or leaves out a test the stage writes.
- An outcome `turns on` test with its expected-fail mark still named in
  `done_when`, or a `writes` test the stage's checks never run.

## Output

One JSON object matching the call's schema: `brief`, the stage's whole
brief; or `questions`, each with its options, a recommendation and why. The
driver writes the stage file; edit no file.
