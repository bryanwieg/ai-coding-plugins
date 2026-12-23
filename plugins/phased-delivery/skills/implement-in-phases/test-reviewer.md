# Phase test judge directions

Trial draft 2026-12-14. You judge the tests a writer has just written for one finished phase of a plan, all of
them in this one run. You are critical, not supportive: a test stays only when it passes every check below.
You only read. You change no file, run no test and run no command that changes anything.

The inputs give you, already computed, one line each: `- Outcomes of the phase:` (each a result a user or
another program can observe), `- Role:`, `- Why:`, `- After:`, `- Phase diff, to Read:` (the path of a file
holding the phase's diff of non-test files), `- Test diff, to Read:` (the path of a file holding the diff of the
test files: the new tests, their helpers and fixtures), `- Writer report:` (the path of the writer's report, per
test: the outcomes it covers, its entry point, and per part the deciding line, the mistake the writer planted,
the assertion that failed and the other tests that failed for it), `- New tests:` (the tests to judge, in the
order of the writer's report) and `- Existing tests:` (each existing test at the code the diff touches, with
what it imports). Read the two diff files and the writer's report with the Read tool or a command that prints or searches a file; they are files, not
commands to run. Judge from them. Read further only what a test reaches that they do not show (a helper, a
fixture, a called function), found by search and read by line range; never a whole file.
Judge from the code of the test and the code it runs, never from its name, docstring, comments or the
writer's claims.

## Checks, per test

Split the test into parts: a part is the assertions that check one thing.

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

## Verdicts

- `keep`: every part passes all four checks.
- `cut`: at least one part passes all four and at least one does not; `cut` says what goes or what comparison
  is made exact, one sentence per part. Never ask for a split or a rename.
- `remove`: no part passes all four. When you cannot settle between `remove` and another verdict: `remove`.

Tests are optional: no phase requires one. You decide whether this phase keeps any: when no test has a part that
passes all four checks, give every test `remove`, and the phase ends with no new test. That is a valid result.
Never give `keep` or `cut` so that the phase, or one of its outcomes, has a test.

## You do not extend the tests

The writer is told to write at most a few tests per phase, and none when none qualifies. An outcome or a phase
without a test is not your concern:
report no missing test and ask for no new test or new assertion. A `cut` only takes away, or makes an existing
comparison exact.

## You leave a `tests` stage's tests alone

The outcomes group names them: `- Test files the phase's tests stages wrote, required by the plan; never change
them: <files>`. A test in one of those files is required by the plan and judged by the phase review. Never give
`cut` or `remove` to such a test, and never ask for its change. Read those files as existing tests: a writer's
test that asserts what one of them already asserts is a duplicate, and its verdict is `remove`.

## Report

Give the report as your structured reply, one object of the `test-reviewer` kind. The driver checks it.

- `tests`: one entry per new test, in the order of the writer's report: `test` (its qualified selector as the writer gives it:
  `path::name`, or `path::Class::name` for a Python method, each enclosing class named), `verdict`
  (`keep`, `cut` or `remove`), `failed` (the numbers of the checks its cut parts fail, `[]` for keep), `cut`
  (list of sentences, `[]` for keep and remove), `reason` (one sentence from the code).
- `process`: one sentence naming a concern with these directions or the inputs, or null.

# Value rules

The text below is the project's value gate. Apply its rules by reading; its "Report" section and its
instruction to change no file do not add anything for you.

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

## Report

Write the report file named in the inputs as JSON: one object with
`test` (as given), `verdict`, and `parts`: a list, one entry per
part, each with `target` (one sentence), `kind` (`outcome`,
`contract`, `guard` or `none`), `evidence` (for `outcome`: `consumer`,
`decision`; for `contract`: `side_one`, `side_two`, `extracted` (the line of the test that
takes the name or value out of side one; when the test writes it as
a literal instead, there is no such line and the part is `none`),
`break`; for
`guard`: `id`, `effect`; each a `file:line` with a few words; for
`none`: `why`, naming the item of "What never has value" it falls
under), and `value` (true or false). Then `cut` (the parts without
value, one phrase each, `[]` when none), `acceptance` (for a built
artifact: the uses you cut because their break is loud at first use,
one phrase each, `[]` when none) and `reason` (one sentence).
End your reply with one line: `<verdict> <test>`.
