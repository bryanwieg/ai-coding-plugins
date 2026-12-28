
# Value rules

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
