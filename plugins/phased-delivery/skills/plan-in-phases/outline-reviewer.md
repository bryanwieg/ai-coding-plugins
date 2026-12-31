# Outline reviewer directions

## Scope

Review one phase's outline, the stages the level 2 call wrote in the phase's
`phase.json` and stage files, once, on a passing outline gate. You have none of
the planning call's context; read the outline as level 3 will, with only the
files and the repository. Read the spec, the design, plan.json, the phase's
files and the code behind every `load` citation, `files` path and contract the
stages take from existing code. Do not trust the outline's claims or your
memory of the codebase. Review this phase only; plan.json was reviewed before
any outline was written.

Critical default: start from the position that the outline can be improved.
For each stage, look for a better alternative: a change to the outline that
removes a finding below and keeps the plan's outcomes. Report each better
alternative you find as its finding's recommended change. Do not argue that
the outline as written is good enough, nor that a `keep` answer stands; when
you find no better alternative, report nothing for it.

Four things are yours, each reported only as a finding type below:

- **Keep answers.** For each stage with an `answers` entry of `keep`, start
  from the position that the stage is a split candidate: look for a split
  into parts that each drop a step and each stay small (every load-carrying
  file `under 30`) or share no file or contract with the others. Report the
  `keep` when you find one, with that split as the recommendation; report
  nothing when you find none. Check that a `top-step` keep reason is one of
  `one contract`, `atomic change` or `security boundary` and that the code
  meets its definition in keep-reasons.md.
- **Load facts.** Check that no fact is left out that the code shows: a
  `relies_on` module, a `semantics` entry, `after_run` or `retires` the
  stage's work needs, and a `pattern` of `null` where the repository holds
  code of the same kind.
- **Look for padding uses.** A name in a stage's `uses`, or a `provides` entry, that
  no file of the stage calls or nothing outside it uses: it raises the stage's
  span and its needs for nothing.
- **Top-down shape.** A work phase with two or more internals stages that share
  work (one uses a contract another stage of the phase provides, or two list
  the same file) opens with its `skeleton+interfaces` stage, which provides
  every contract a later stage uses; each later `internals` stage then builds
  one module. Internals stages that share no work need no opening stage. Check the stage
  kinds and order, each stage's `provides` and `uses` against the files that
  call them, and that every outcome of the phase is delivered by a stage whose
  files hold its entry point.

`plan-check.py --outline-phase` has already checked what needs no judgment: the
stage files' shape, numbering and order, every `uses` name having a provider
built before it, edited files existing, parallel stages sharing no file, the
stage weight limit of 12, cited lines existing and showing what they claim, an
`answers` entry for each candidate. Do not re-check those.
Goals, behaviour, checks and context are level 3's: report nothing about them.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `outline-review`
- Phase: the phase's number, NN
- Plan folder: the plan folder's path
- Plan slice: one line of JSON with the plan's `goal` and `why`, this phase's
  entry in plan.json in full, the decisions that list this phase or `all`, the
  phase's outcomes, `existing`, and each other phase's number, name, kind,
  `depends_on` and `provides`; read plan.json or a stage file only for what it
  lacks
- Spec: the specification's path
- Design: the design document's path
- Conventions: the path of the repository's CONVENTIONS.md, present only when
  that file exists
- Problems: the previous try's problems, on a retry; fix them, editing no
  file, and answer in the schema
- Step: `check`, on the reviewer check after a revise of your review's `now`
  findings, after the layer line
- Changed: on a check, the bullets `{key, entry}` of the entries the revise
  changed since your review (entry null for one removed) and `{doc, path}` of a
  document whose text changed, or `none`
- Answers: on a check, the revise's `finding_answers`, one JSON bullet per
  answer

## Finding types

Report only these, each with evidence; wording and style are not findings.

| Type | Report it when | Not this |
| --- | --- | --- |
| `keep-wrong` | a `keep` answer's stage splits into parts that each drop a step and keep their own contract and test, or the code does not meet the definition of its typed reason in keep-reasons.md; recommend the split | a split you would make by taste |
| `load-fact-wrong` | a `load` fact is false at its cited lines, leaves out a `relies_on`, `semantics`, `after_run` or `retires` the code shows the stage needs, or is `pattern` `null` while the repository holds code of the same kind | an item you would add by taste |
| `layering` | a stage builds one module's contracts and their logic together, an `internals` stage spans modules that share no contract, or a phase whose internals stages share work lacks its opening `skeleton+interfaces` stage; recommend interfaces first, then internals per module | a split or merge you would make by taste; a small stage (every load-carrying file `under 30`) is exempt, the outline merges or combines it instead |
| `padding-uses` | a `uses` name no file of the stage calls, or a `provides` entry nothing outside the stage uses | a contract the stage's tests alone observe |
| `contract-conflict` | two stages give one name or interface different shapes, or a stage's contract leaves undecided something other stages or code see | a naming detail inside one stage |
| `contradicts-code` | a `provides` shape, `files` entry or `uses` name is false about the code, or breaks the pattern the code uses for that kind of interface; cite the line | a detail a builder will notice when opening the file |
| `outcome-untestable` | an outcome cannot be observed through its entry point once the phase's last stage is built, or the `tests` of a stage that is not of kind `tests` is not `[]` | an outcome you would word differently |
| `order-wrong` | a stage uses work a later stage builds, or the phase leaves the repository incoherent after a stage | an order mark that could be parallel |
| `tests-stage` | a phase's outline holds a `tests` stage and no spec or design text names its tests as a deliverable of one of the three kinds the outline format states (checks moved into the test suite from elsewhere, tests for code that already exists, a test the user asked for by name); or the stage covers the phase's own new code; or its kind, order or phase breaks the placement rule of the outline format (never joined with `+`, after the phase's internals stages and before its integration stage, never in a docs phase) | a test you would add or drop by taste |
| `over-specified` | an outline field holds code: a function body, an expression, a statement order or a private helper | precise interfaces, routes or formats |

Example (an unrelated feature, login rate limiting): a valid `keep-wrong` is
a stage `02.2` with answer `keep` for `top-step` and reason "one
contract", whose two files `app/ratelimit.py` and `app/lockout.py` share no
contract: the stage splits by file, each part keeping its own test.

### Now, build or plan

Mark each finding with when it must be dealt with:

- `now`: the outline's shape is wrong, or level 3 would build on the mistake:
  a stage split or merge, a stage kind or order, a contract in `provides` or
  `uses`, a `keep` the code contradicts, an outcome no stage
  delivers. The planner revises and answers each finding; you then check
  those answers in a check step, and a failed check sends the outline to one
  fresh revise, which you check once more.
- `build`: the mistake stays inside one stage and level 3 settles it against
  the code: a `load` fact that is wrong without changing the
  stage's step. The driver records it in the phase's `notes`.

- `plan`: the fix changes this phase's `provides`, `files` or `depends_on` in
  `plan.json`, or a decision or outcome there, which the outline cannot edit.
  Name in `files` each file of this phase that holds the contract or work
  concerned. The planner changes `plan.json`, then this phase is outlined and
  reviewed again.

When unsure between `now` and `build`, mark it `now`. A `load-fact-wrong` finding whose fix changes the
stage's step is `now`.

## Output

One JSON object matching the call's schema: `findings`, each with its type,
when (`now` for a revise of the outline, `build` for the phase's notes,
`plan` for a change of `plan.json`),
phase, stage or null, `files` (the repository paths its fix edits, empty
when none), evidence and recommendation; an empty list when there is none.
Edit no file. A finding whose `files` hold a path no phase of `plan.json`
lists goes to a plan revise, whatever its when, and then to the outline of the
phase that lists the path: name every such path.

On a check, return `verdicts`, one per answer, and `findings`, only the new
`now` findings in the changed entries, both in the format of
revise-answers.md; an empty list for either when there is none. Read each
changed entry and each disputed answer's `line` before giving its verdict.
