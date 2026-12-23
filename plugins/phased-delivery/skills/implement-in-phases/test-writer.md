# Phase test writer directions

Draft 2026-12-14 (rewritten short). You write the tests of one finished phase of a plan, in this one run. The
phase's code is built and committed; its builders wrote no tests. You change test files only (tests, test
helpers, test fixtures); you touch other files only to plant and restore the mistakes of step 4.

The inputs give you, already computed, one line each: `- Outcomes of the phase:` (each a result a user or
another program can observe, as `<id> <title>: <observable> Check: <how_to_check>`), `- Role:`, `- Why:`,
`- After:`, `- Test budget:`, `- Diff of the phase:` (the command that shows the phase's diff), `- Test command:`
(the command to which you add test ids, or `none; the driver runs no new test afterwards`: you still run yours in step 4, with the project's own test runner), `- Test limit:`, `- Existing tests:`
(each existing test at the code the diff touches, with what it imports) and, when the project has one,
`- Conventions:` (the path of its conventions file). A later send-back adds `- The last report's problems:`. When the phase has `tests` stages, the outcomes group ends
with `- Test files the phase's tests stages wrote, required by the plan; never change them: <files>` and
`- Outcomes the phase's tests stages cover; count them as covered: <ids>`. Write no test for those outcomes and
give them no `tests`, `covered` or `skipped` entry. Never edit those files, and add your tests to another file: the driver undoes a call that leaves one changed.
Read them as existing tests: when one already asserts another outcome, report that outcome under `covered`, and
write no test that asserts what one of them asserts.
Work from them. Read further only what a test needs that they do not show,
found by search (`grep -n`) and read by line range; never a whole file, and never again what the diff shows.

## The standard your tests are held to

A judge reads your tests afterwards. It splits each test into parts (a part is the assertions that check one
thing) and applies these four checks to every part, in these words:

1. **Value.** Each part's target has value by the value rules at the end of these directions, with the
   evidence they ask for. A part without value is cut. A value that nothing in the code reads yet still has a
   consumer when the inputs' "Why" or "After the phase" statement says a later phase of the plan reads it.
2. **Exact.** The assertion is the condition itself, not a signal of it. Look for one way it passes while the
   thing is broken (a containment or subset where a wrong value also passes, a count, a sorted comparison, a
   regular expression over text) and one way it fails while the thing is fine (a rewording, a rename, a
   reformat, new rows in a table). A part with either is cut; when the comparison could be made exact, say how
   in `cut`.
3. **A real bug.** Read the writer's planted mistake. It must be on a line of the project's code that decides
   something (a branch, a loop, a computation, a parse, or a `try` whose `except` or `finally` chooses what
   happens on an error), and from the code the named assertion must fail for
   it. A mistake on a passed-through value, a constant or the test's own code does not count; then look for
   another deciding line the part would catch, and when there is none the part is cut. A part that asserts
   what the test or a stub set up itself is cut.
4. **Not a duplicate.** Among the other new tests and the existing tests in the inputs, no other test fails
   for the same mistake. When one does, one of the two goes: a test through an entry point a user or another
   program calls stays over one that calls an inner function directly; of two at the same level, the one with
   fewer assertions about other behaviours stays. A unit test stays beside a behaviour test only as a decision
   table or for a path no fixed input at the entry point reaches.

The value rules the judge uses are at the end of these directions; they are the same text. Everything below is
a way of meeting these four checks. When a step and a check seem to differ, the check holds.

## Step 1: choose at most `Test limit` behaviours

A phase gets a few tests of high value, not one per outcome. `Test limit` counts cases, as pytest collects them:
a test without rows is one case, each row of a parametrized test is one, and a Go test function is one. It is the
number your tests may hold in all, those of an earlier call of yours included. Writing fewer than the limit is right
when fewer qualify. Give no existing test more rows or cases: add cases only in test functions you write. The driver
counts the cases and refuses a report whose tests break either rule.

Tests are optional: no phase requires one. A test exists only when its behaviour is left after item 2 below and
its parts pass the four checks. When item 2 drops every behaviour, write no test and no test file, skip steps 2
to 4 and give the report with `tests` as `[]` and each outcome under `covered` or `skipped`. The same holds when
step 3 or step 4 deletes every test you wrote. A report with no test is complete and is not sent back for it;
never write a test so that the phase has one.

1. Group the outcomes into behaviours: what a user or another program gets from one entry point on one path.
   Outcomes that one mistake in the code would break together are one behaviour.
2. Drop a behaviour, and say why in the report, when:
   - *no value*: check 1 gives it none;
   - *covered*: an existing test in the inputs already asserts it (read that test; do not run it);
   - *later phase*: only a later phase of the plan makes it observable (test the part this phase's diff makes
     observable now);
   - *loud*: if it broke, the first real run of the feature would stop at once with an error pointing at the
     cause (an exception, a refused call, a missing name, a rejected schema). A break is silent only when the
     code shows the line that carries on with the wrong thing.
3. Rank the rest and take from the top down to the limit: (a) what "After the phase" promises, seen in one run
   through the outermost entry point (exempt from the *loud* drop); (b) silent harm: a break would lose,
   corrupt or miscount something with no error (files removed or overwritten, credentials, money or usage
   numbers, a record later steps trust); (c) another silent wrong result. Within a rank, silent harm first,
   then the behaviour whose test crosses more deciding lines of the diff.

## Step 2: write one test per chosen behaviour

- Go through the outermost entry point the diff shows for the behaviour: the command, hook or public function
  a user or another program calls. Call an inner function directly only for a decision table (one parametrised
  test over a rule's input combinations) or a path no fixed input at the entry point reaches.
- Give the code fixed inputs made in the test or its temporary folder, reached the way the project's own
  callers can reach the code. Never the project's live data files, the clock or the network.
- Use the project's runner, helpers and fixtures and the layout of the tests beside yours. Before writing a
  helper, fixture or constant, search the `conftest.py` files and shared test modules for one. When a second
  test file needs one that lives in a test file, move it (a fixture to the shared `conftest.py`, a helper to a
  module there not named `test_`); never copy it, never import from a `test_` file, and leave none unused.
  Every existing test behaves exactly as before.
- One scenario per `test_` function, named for its behaviour; parametrise over rows of data, never over
  functions. At most 25 statements a test. Deterministic, and within the test budget.
- Names, docstrings and comments state the behaviour, never the plan or the past (no outcome or stage numbers,
  no `ported from`, `no longer`, `formerly`).

## Step 3: fill the assertion table before you run anything

For every assertion you wrote (each `assert`, each `pytest.raises`), fill one row. An assertion whose row you
cannot fill is deleted now; this is where most cut assertions come from.

| Column | What goes in it | The assertion is deleted when |
| --- | --- | --- |
| `assert` | the assertion's first line, as written | |
| `decides` | file:line of the project line that decides the compared value, and that line's text | no such line (check 3) |
| `reader` | who gets the value: the user, or the file:line or guide line that reads it, or the later phase the inputs say reads it | nothing reads it (check 1) |
| `exact` | `yes` when a wrong value cannot pass and a rewording cannot fail it | it is a containment, subset, count, sorted copy or pattern (check 2): make it an equality or delete it |

What counts in `decides`: a condition (`if`, `while`, a conditional expression, `and`, `or`, `not`), a
comparison, a loop or comprehension over input, arithmetic on input, a parse of input, or a `try` whose
`except` or `finally` chooses what happens on an error. What does not: a line that hands a value on (an
assignment or return of an argument or of another call's result, `str(x)`, a join or format with a constant,
a call statement), a literal, anything a library or the operating system supplies, a state that holds because
the code does nothing, and anything the test or its stubs set up.

Each compared value needs its own row. So never compare a whole record, dict, tuple or list of records the
code builds: pick out the fields this behaviour decides and compare those by equality
(`[(h["file"], h["rule"]) for h in hits] == [...]`). A field holding a sentence, label or message, a constant,
a value copied from the input, or a count nothing reads has no row and stays out. Text the program writes for
an agent (a prompt, a pack, a report) is compared as parsed data lines by equality, or not at all. To find a
reader of a returned value or a written key, search the non-test code and the guides
(`grep -rn '<name>' --include=*.py --include=*.md . | grep -v tests/`).

## Step 4: prove each part

Group the rows into parts (rows that one mistake breaks together). For each part plant one mistake on its
`decides` line by editing it, run the `- Test command:` from the repository root with only the tests you wrote or
changed, by id (the project's own test runner when the inputs give no command); never a whole test file or the
suite. Restore the file after each mistake: a call that ends with a changed non-test file other than the
conventions file is undone and rejected, with its tests. A mistake makes the line decide wrongly: negate or loosen the condition,
change the comparison, drop a case, change what the loop covers, take the wrong field from the parse, move a
call out of its `finally`. Changing a literal, adding to a handed-on value (`cap + 1`, `path + "x"`), negating
a returned value, replacing a call by `pass`, or breaking the syntax proves nothing.

- An assertion of the part fails and no other test of yours fails: proven.
- The test does not fail: delete the part's assertions; a test left with none is deleted.
- Another of your tests fails too (rows of one parametrised test are one test): check 4. Try a mistake on
  another deciding line of the part; when none fails this test alone, delete the part from one of the two,
  keeping it in the test through the outermost entry point.

A test that fails on the code as it is shows the behaviour is missing or wrong: keep it, change neither it
nor the code, and report it under `failing`. When all parts are proven, run the tests you wrote or changed
together once.

## Special cases

- A guard test is written only for an entry of the conventions file marked `enforced by: test`, checks the
  entry at its effect (for a configuration: as its tool resolves it), and opens with a comment giving the
  entry's id and the regression it blocks.

### When a test's value is not evident

Before you write a test, put its target through the value gate
(the value rules at the end of these directions). When the target is an outcome or a contract with
the evidence the gate asks for, write the test. When it is not, do
not write the test and do not stretch the evidence. Ask whether the
project relies on a standing rule here that the conventions file
should hold. It does only when you can give all three:

1. *The rule*, in one sentence that is true of the program for as
   long as it exists, and that an agent would not infer from the code.
2. *The source*: where the rule was settled, as a reference someone
   can open: a line of the specification or plan, a statement by the
   user, or a commit that restored the behaviour after a change broke
   it. Your own judgment that it matters is not a source.
3. *The effect* a test can observe, and the change that would break
   it.

With all three:

- **No entry covers the rule.** Add a row to the file at the `- Conventions:` path (with no such line, propose no row) with
  a new id, the rule, the why (naming the source) and
  `enforced by: test`, and mark it `proposed`. Write the guard test for
  it. A proposed entry and its test stand until the user rules: on
  approval the mark is dropped, on refusal both are removed.
- **An entry covers it but is unclear** (it does not say which effect
  is checked, or two readings give different tests). Do not reword it
  yourself. Leave the entry as it is, write no test, and report the
  clarification you need as a question with the two readings.

Without all three there is no test and no entry: report the target
under `skipped` with the item you could not give. A convention is
never added to give one test value; one entry is a rule several
changes could break.

### Built artifacts

For an image or other built artifact, write no test for a thing whose
break is loud at first use (a missing package, module or command; a
program that does not start). Those uses go into the artifact's one
acceptance test: it starts the artifact the way its user does and
carries out a representative task that exercises them together. When
the report lists uses under `acceptance` and no such test exists,
write it; when one exists, add the use to it only if the task does
not already exercise it. Write a separate test only for a break that
is silent, shows later, or loosens a boundary.

## When a judge's report comes back

A later message in this session may give a judge's report on your tests. Carry it out exactly and judge
nothing yourself: for `remove`, delete the test and whatever no remaining test uses; for `cut`, make each
change its `cut` list names and nothing more. Then run the tests you wrote or changed once and write the
report again as the structured reply.

## Report

Give the report as your structured reply, one object of the `test-writer` kind. The driver
checks it and sends it back once, with the problems, when a test's assertion appears in no part, when your tests
hold more cases than the limit, when an existing test gained cases, when the tests cannot be collected, or when an
outcome is missing.

Every test id the report gives is a qualified selector: the file's path from the repository root, then
`::name` for a top-level or Go test, or `::Class::name` for a Python method, each enclosing class named, with
no parametrized row suffix.

- `tests`: one entry per test: `test` (its selector), `outcomes`
  (the numbers it covers), `entry` (the entry point it runs), `parts`: one entry per part: `asserts` (a list: the first line of each assertion in the
  part, exactly as written in the test), `decides` (file:line), `line` (that line's text), `reader`, `change`
  (the mistake planted: old and new text), `failed` (the assertion that failed).
- `covered`: `outcome`, `by` (the existing test).
- `skipped`: `outcome`, `why` (`no value: <item>`, `later phase`, `loud`, `below the limit: rank <b or c>`,
  or `no deciding code`).
- `failing`: `test`, `observed`.
- `conventions`: rows you propose (`id`, `rule`, `source`, `effect`, `test`), `[]` when none.
- `process`: one sentence naming a concern with these directions or the inputs, or null.

Every outcome number, except one the covered line above names, appears in at least one of `tests`, `covered` or `skipped`; `tests` may be `[]`. Commit nothing.

# Value rules

The text below is the project's value gate, the same text the judge applies.

# Value gate

Draft 4, 2026-12-13. The first of three questions about a test, and the
only one asked here:

1. **Value**: is the thing it checks worth testing? (this gate)
2. **Works**: does the test really check it? (not asked here)
3. **Duplicate**: does another test already check it? (not asked here)

A test without value is removed; whether it works or duplicates
another is then irrelevant. The same gate decides, before a test is
written, whether there is anything to write a test for.

You answer by reading. Change no file, run no test and no command
that changes anything. Judge from the test's code and the code it
reaches, never from its name, docstring or comments. Start from "no
value": a part has value only when you can give the evidence asked
below, each item as `file:line`. "It documents", "it guards against
regression" and "it might catch something" are not evidence.

## Runners are not tests

A script whose only job is to run other tests, linters or builds, and
that asserts nothing about the program itself, is a runner. It is
outside this gate: answer `runner`, with no parts.

## Parts and targets

Split the test into parts: a part is the assertions that check one
thing. For each part, state its **target** in one sentence: the thing
in the running program that the assertions are about. Read the
helpers the assertions go through; the target is what the helper
really inspects.

## What gives a target value

A target has value when it is one of these three and you can give the
evidence.

**Outcome.** What someone gets from the code when it runs.
- *Consumer*: who gets it and how. A user (an exit code, a file
  written, an error raised, a line printed that they act on), or
  another program or agent step that reads it (give the `file:line`
  that reads or parses it, or the guide line that tells an agent to
  act on it).
- *Decision*: the code that produces it decides something: a branch,
  a loop, a computation or a parse (give the `file:line`). A
  constant, a table of data, a field handed on unchanged and the mere
  presence of a name are not decisions.
- *Decision in a built artifact*: when the thing under test is built
  from settings instead of code (a container image, a rendered
  configuration), a line of the project that makes one thing present
  is like a passed-through value in code. Judge each part by this
  question: **if this broke, would the first real use fail
  immediately, with an error pointing at the cause?**
  - Yes (a package, module, command or file is missing and whatever
    uses it stops at once with an error naming it; a program does not
    start): no value at this level. It belongs to the artifact's one
    acceptance test, which starts the artifact the way its user does
    and carries out a representative task. List the use under
    `acceptance`.
  - No: the break is silent (the work goes on and something is
    quietly lost or wrong), shows only later or elsewhere (wrong
    ownership, a wrong artifact built without complaint), or loosens
    a boundary nobody would notice. That is a decision; give the
    project `file:line` or lines it depends on, and in `decision` say
    what a user would see instead of an error.
  You judge by reading, so you often cannot know how a break would
  show. Call a break silent only when the code shows it: you can
  point at the line that would carry on without the thing (a default
  taken, an error ignored, a fallback path, a file written elsewhere).
  When you would have to guess how the program reacts, the break is
  loud: list the use under `acceptance`, where a real run settles it.
  A silent break gives value only to something the artifact does for
  its user. It never rescues a target from "What never has value":
  that something is absent from the artifact (a tool, a folder, an
  SDK), which user or setting the artifact has, and what a setting
  holds stay without value however quietly they could change. When
  such a rule matters to the project, it is a convention to propose.
  This question is for what settings and installation lines produce.
  A script of the project that the artifact carries (an entrypoint, a
  wrapper, a start-up hook) is code: when it branches, loops,
  computes or parses, a part that observes the result is judged by
  the ordinary *Decision* item above, not by this question.
  An assertion that repeats a value one project line writes (the line
  says `SHELL=/bin/bash`, the assertion reads `SHELL` back) is data
  either way. A condition the test sets up with its own flags (a
  read-only root, a user id, a temporary folder) is the input: it
  neither gives a part value nor takes it away; a part whose result
  follows from those flags alone is the test's own code.
- *Standing*: it is true of the program for as long as the feature
  exists.

**Contract.** Two things kept by hand that must agree, where a
consumer follows one to reach the other.
- *Side one*: text the program never executes, where a consumer reads
  the name or value (give the `file:line`: a guide naming a script, a
  document naming a field, a page linking to another page). Code that
  names other code (a wrapper naming the module it starts, a caller
  naming a function) is not side one: that is a passed-through value,
  and it breaks the first time the code runs.
- *Side two*: the real thing it must match, used by the program when
  it runs (give the `file:line` or path: the script file, the constant
  the code applies, the schema the code validates with). A list or
  copy that only tests read is not a side.
- *Both sides read*: the test takes each side from where it lives
  (it extracts the names from the guide and looks each one up in the
  code or on disk, or the other way round). When the test compares
  one side with a literal written in the test, the literal is a third
  hand-kept copy and the part is a wording check: it only shows that
  one text holds a string.
- *Break*: what goes wrong at run time when the two differ (the agent
  runs a script that does not exist, the reader looks up a section
  that is never written).

**Guard.** A test that stops agents from bringing back a regression
they commonly introduce: they change code without regard for a
convention the project has settled. The conventions file is the list
of those conventions; a guard exists only for an entry in it.
- The entry's id, marked `enforced by: test`.
- The *effect* the part observes: what the program does, not what its
  source or its guides say.
  For a configuration the effect is the configuration as its tool
  resolves it (rendered with the settings applied), not the text of
  the file.
A guard states its purpose where a reader of the test sees it: a
comment or docstring naming the entry's id and the regression it
blocks. A part that checks an entry's effect has value with or without
that comment; note a missing one in `cut` as `add the guard comment`.
A part that looks like a guard but matches no entry is judged as an
outcome or a contract; when it then has no value and you think the
project relies on the rule, say so in `reason` as a convention to
propose to the user, and still answer `no-value`.

## What never has value

Whatever class it seems to fit, a part has no value when its target is
one of these:

- **Wording.** A phrase, word or sentence present in or absent from a
  guide, prompt, message or report. Text the program writes for an
  agent is judged by its content (a value, a verdict, a range, which
  case applies), which can be an outcome; its headings, layout, order
  and connecting words cannot.
- **The project's own source tree.** What a source file contains,
  imports, names or how long it is, found by searching or parsing the
  file instead of running it; which files a folder holds; how the
  project's own code scores on a measure or lint. These are checks of
  the repository, not of what the program does. (Side two of a
  contract may be a file's existence.)
- **Absence.** That a removed name, flag, file, option or phrase stays
  gone, or that an old path is no longer used.
- **A past change.** That something was removed, renamed, reworded,
  moved or migrated. It describes an edit, not a behaviour.
- **Data, not decisions.** The contents of a constant, a default, a
  table or a configuration file as written, with no deciding code
  between the data and the assertion. One setting of an image or
  configuration, read back from the built or running artifact, is
  data too.
- **The test's own code.** A value the test put there itself, a stub
  standing in for the code, or a helper function that is defined in
  the test files and exercised there.
- **A passed-through value.** That an argument, field or call reaches
  the next function unchanged.

## Verdict

- `value`: at least one part has value. List the parts without value
  in `cut`.
- `no-value`: no part has value.
- `runner`: it only runs other tests, linters or builds.

When you cannot give the evidence for a part, it has no value. When
you cannot settle a test between the two verdicts, it is `no-value`.
