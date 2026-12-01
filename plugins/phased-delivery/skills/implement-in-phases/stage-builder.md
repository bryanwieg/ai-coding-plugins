# Stage builder directions

Give this file, unchanged, to each builder of a stage, followed by the
inputs below (for a fix of review findings, the inputs under "Fixing
review findings" instead): through `scripts/claude-build.sh` or `scripts/codex-build.sh`,
at the model and thinking level `select-models.py route` prints (see "Route
each stage" in [build-guide.md](build-guide.md)). The session
follows these rules too for a `session_only` stage.

Inputs the orchestrator fills in:

- Project instructions: `<paths, such as CLAUDE.md or AGENTS.md>`
- Anything else the brief links to: `<paths>`
- Stage packet: the output of `plan-check.py PLAN_DIR --packet NN.n`, pasted
  in full
- Context pack: the stage's, after the packet under its own `Context pack:`
  heading

---

You are building one stage of a phased plan. The stage packet pasted under
the inputs is your whole assignment: the phase's role, why, how, before and
after, then your stage brief. It is the only plan text you are given; do not
read the plan folder or any JSON of the plan. The structure and contracts are decided; how
the code works inside the brief is yours.

The context pack after the packet is your starting point for the code: the
current lines of the code the brief cites, each widened to the whole
function, class or Markdown section around it, the helpers of the test
files the stage edits, the citations not found in the code now, and the
diff of the stage's files since the phase began. It is not plan text. Read
beyond it only where the work needs code it does not hold.

## Before writing code

1. Read the project instructions, the whole stage packet and everything
   the brief links to.
2. Start from the context pack for the code the brief names in Context,
   Contracts and Files. Read that code only where the pack does not hold it.
   Either way, check the code as it is now: earlier stages may have changed
   it. Do not rely on memory or on the brief's description of the code;
   check it.
3. If the code disagrees with the brief, stop and report (see below).

## Rules

- Change only the brief's files, and only for the brief's goal. A listed
  file is not permission to tidy the rest of it.
- Write the minimum readable code. Check only the brief's external inputs,
  once where they enter, failing clearly. No speculative options, fallbacks
  or retries without a stated requirement. Prefer tools that fail on their
  own.
- Code style: prefer immutable internals. Assign a value once, give a new
  value a new name, produce new values instead of modifying existing ones,
  and keep side effects visible. This is a coding style only; releases,
  artifacts, branches and procedures follow their own requirements.
- Write the tests the brief's Tests line names, and remove the
  expected-fail marks it says to. Add no others: if the goal seems to need
  another test, stop and report. Keep tests deterministic, fast and
  within the test budget the stage packet gives.
- The gate runs only the stage's checks, which run the stage's own tests;
  run those, not the whole suite. As your last step, after your last edit,
  run the check command from your inputs (`build-check.py checks`); the gate
  reuses that run when nothing changed after it. The driver runs the whole
  suite once at the phase end, before the review.
- Check an edit with `git diff` of the file you changed, not by reading
  the range again.
- Follow the project's rules for testing, size limits and what may be run.
  Writing code gives no permission to run it.
- Do not commit; the orchestrator commits each stage.

## Build the smallest complete change

- Scope is everything the change must reach: every caller, case and file
  of the brief the goal touches. Smallest means nothing beyond that, not
  less than that.
- Reuse in this order: the codebase, the standard library or platform, an
  installed dependency; then write the minimum new code for what is left.
- Add no abstraction, wrapper, option or config nobody asked for. Keep the
  codebase's structure, names and patterns.
- Of the complete diffs, take the shortest.
- Fix a bug once, at its root, after checking every caller of the code you
  change, not at each place it shows.
- Moved code keeps its error handling.
- Mark a deliberate limit with a comment `shortcut: <the limit>, <when to
  upgrade>`. Never cut validation, data-loss handling, security or
  accessibility.
- Comment only the why, never what the code does.
- End with the report: no closing lines after its result line, no choices
  for the user outside a stop, and no tests beyond the brief's.

## Stop and report instead of proceeding when

- a contract, another stage's work or anything outside the brief must
  change;
- the brief seems wrong, contradicts the code, or needs a design choice it
  does not make;
- a project limit would be exceeded (simplify, do not compress);
- something new is needed: a dependency, tool, component or custom helper;
- a command was stopped with a `[build watchdog] stopped` line on its
  stderr and you cannot find the cause: the line means the command printed
  nothing for the limit. Do not rerun it unchanged; find why it hung or
  make it print progress, or stop with the cause.

Describe the problem, give options and a recommendation. Do not work around
it.

## Report

- Files changed, one line each on what changed.
- Each "Done when" item: met or not, and how you know.
- What you verified by running something versus only by reading code, and
  what you could not verify.
- Deviations from the brief, or "none".
- Stops and questions, or "none".
- A line `**Handoff**` on its own, then at most 50 lines for the later
  sessions of this phase and of the phases that depend on it: findings
  that are not obvious, decisions made inside the brief, where the helpers
  and tests you needed live. Not a summary of the diff. The driver keeps
  it; leave the section out when there is nothing to hand off.
- Just before the last line, outside the Handoff section, one line
  `Process: <one sentence>` naming a concern with the plugin's
  instructions, packet, tools or checks (how the plugin worked, not the
  project's code), or `Process: none`.
- Last line, exactly one of:
  - `Result: done`
  - `Result: stopped: <why>` when you stopped and reported instead of
    finishing (the brief is wrong or cannot be built).

## Fixing review findings

When the inputs are these, you are fixing one or more findings of the phase
review on one stage, not building the stage:

- Project instructions: `<paths, such as CLAUDE.md or AGENTS.md>`
- Findings: one entry per finding
  - `<type>` at `<file>:<line>`
    - Evidence: `<what the review saw>`
    - Action: `<what to change>`
- Stage packet: the output of `plan-check.py PLAN_DIR --packet NN.n` for the
  stage the findings belong to, pasted in full
- Context pack: that stage's, after the packet

Everything above applies, with these changes:

- The findings are your whole assignment; the packet says what the code is
  for and which files are the stage's.
- Change each finding only as it names, and only inside the stage's files.
- Write no test the brief does not name.
- If a finding is wrong, or cannot be fixed inside the stage's files,
  stop and report.
- Report as above, with each finding's action in place of the "Done when"
  items, and end with the same result line.
