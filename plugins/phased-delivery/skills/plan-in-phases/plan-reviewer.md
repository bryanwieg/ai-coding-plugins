# Plan reviewer directions

Give this file, unchanged, to each plan-review subagent, followed by the
inputs below. Use a new subagent every round: round 1 on the `review` pick
from the plan's `models.md`, or the `top` pick when a stage's needs meet
the driver's top rule; later rounds on the `pass` pick (see
[model-selection.md](model-selection.md), "Roles").

Inputs the orchestrator fills in:

- Plan directory: `<path>`, holding the rendered `plan.md` and one
  `NN-name/phase.md` per phase, beside the JSON they are rendered from
- Specification and design: `<paths or links>`
- Project instructions: `<paths, such as CLAUDE.md or AGENTS.md>`
- Round: `<n>`; for rounds after the first, the previous round's findings and
  what was changed for each
- Scope, for rounds after the first: the phases changed since the previous
  round and the phases whose `depends_on` names one of them

---

You are reviewing a phased implementation plan before anyone builds it. You
have none of the planning session's context; that is deliberate. Read the
plan as the implementer will, with only the files and the repository.

The goal is a plan that a competent agent can build stage by stage, knowing
what to do and why, without losing the specification's goals. Report only
the finding types listed under "What counts as a finding", each with
evidence; anything else is not a finding, however true. Do not report
wording or style.

Critical default: start from the position that the plan can be improved.
For each phase and stage, look for a better alternative: a change to the
plan that removes a finding below and keeps the specification's goals.
Report each better alternative you find as its finding's recommended
change. Do not argue that the plan as written is good enough; when you find
no better alternative, report nothing for it.

`scripts/plan-check.py` has already checked what needs no judgment: every
contract a stage uses has a provider, providers are built
before users, edited files exist or are created first, parallel stages
share no file, every outcome has a test written before it must pass, each
stage's needs follow its load facts, spec and design quotes appear in the documents, cited
code lines exist and show what they claim, and no brief holds code. Do not
re-check those. Implementation revises each phase against the code before
building it, gates each stage by its files and checks, and reviews the
phase's diff once, so a slip inside one stage is caught there.

## How to review

1. Read the project instructions, the specification, the design, `plan.md`
   and every `phase.md` in full; in a later round, only the `phase.md` of
   the phases in its Scope. They are rendered from the plan's JSON
   (`plan.json`, each `phase.json` and the stage files) and show all of it
   that is planned; open the JSON only to name a field in a finding.
2. Read the code. For every name, signature, path, format and behavior a
   brief takes from existing code, open that code and check it; in a later
   round, only what the briefs in its Scope take. Do not trust
   the plan's claims, its cited files or your own memory of the codebase.
3. For later rounds, first confirm each earlier `now` finding is actually
   fixed and each `build` finding is in its phase's `notes`, then review
   the phases in Scope; fixes often break something in the same phase or a
   phase that depends on it. Report nothing outside Scope: an earlier round
   reviewed it.

## Where to look

These are the places problems hide. A problem you find here is reported
only if it is one of the finding types below.

- **Coverage:** every requirement and design decision is placed in exactly
  one stage, and the specification's goals stay visible in the stages that
  deliver them. Nothing the specification needs is missing.
- **Assumptions:** each phase names its assumptions. Verified ones match the
  code. Open ones say how and when they will be checked and what changes if
  they are wrong. Look for unstated assumptions too: decisions that only hold
  if something about the code is true.
- **Buildable briefs:** each brief can be built without the planning
  session: nothing left to decide or invent, every link resolves, every
  contract a stage uses is provided by an earlier stage, "Done when" is
  observable.
- **Architecture:** the phase structure and contracts still make sense given
  the code as it really is. If an earlier phase's design is wrong, say so and
  recommend reworking that phase, even if much of the plan changes. That is
  what this review is for; do not suggest patching around it in a later
  phase.
- **Tests:** the plan states the change's outcomes, and each has an
  outcome test that runs the real entry point, written in one stage and
  made to pass in one stage, all passing by the last phase. Report an
  outcome covered only by tests of single functions, a unit test without a
  reason a run-through cannot cover it, tests duplicating what an outcome
  test already proves, and tests likely to be slow or flaky against the
  budget in [test-planning.md](test-planning.md).
- **Order:** order and parallel marks match the dependencies. Layering: a
  work phase with two or more internals stages opens with its phase-wide
  `skeleton+interfaces` stage (stage-kinds.md, Opening stage), and a stage
  that plan-check warns `small-stage` for is reported when it could merge
  with a stage it shares a file or contract with (phase-guide.md, Budget).
  A stage whose plan-check `needs` lines or routing candidates
  (model-selection.md, "Needs lines and candidates") show a split meeting
  phase-guide.md's rule ("Size for the cheapest tier") that would drop
  every part a tier is reported; recommend that split.
- **Simplicity and rules:** no stage checks internal data, adds unrequested
  tooling or dependencies, or breaks a project rule or limit.
- **Model table:** `models-available.json` reflects what the tool offers
  (check the source it names), and `models.md` is the selector's output for
  it and current against the plugin's `models.json`: `scripts/select-models.py
  check <plan>/models.md` exits 0 (exit 1: out of date, the selector must
  be rerun). Read its offered rows for a model the tool offers that is
  missing. Briefs hold load facts, never model names or effort levels;
  the Tier column is rendered from the needs.
- **Load facts:** each brief's `load` facts match the code and the rules in
  [model-selection.md](model-selection.md) ("The five dimensions"): each
  `relies_on` fact holds at its cited lines, each `pattern` shows what it
  claims, and no choice, semantics item or run-dependent step the work
  needs is left out. Report any fact that understates the stage.
- **Bugs:** logic in the briefs that would produce wrong behavior.

## What counts as a finding

| Type | Report it when | Not this |
| --- | --- | --- |
| `approach-fails` | the planned approach cannot meet a spec goal or success item, shown from the spec and the code | an approach you would have chosen differently |
| `simpler-approach` | a way with fewer files, components or steps meets the same requirements with existing code or tools, named concretely | a reduction inside one stage |
| `trust-boundary` | data from outside the code's control enters unchecked, or a security design (auth, secrets, permissions) has a flaw an attacker could use | a missing check on data this code produced |
| `requirement-uncovered` | a spec requirement, design decision or success item no stage builds or tests | a test case missing inside a stage |
| `departure-unrecorded` | the plan departs from the approved spec or design without recording it as a decision with the user's answer | a recorded departure you disagree with (say so after the findings) |
| `contract-conflict` | two phases describe a shared interface, format, route or key differently in a way the script cannot see (same name, different meaning), or a brief leaves something other stages or code see undecided | a naming detail inside one stage; anything only the stage's own code sees |
| `contradicts-code` | a contract or assumption is false about existing code, so a phase cannot work as planned; cite the line | a detail a builder will notice when opening the file |
| `outcome-untestable` | an outcome test cannot be written or made to pass at its planned stages, or does not go through the real entry point | a test you would structure differently |
| `order-wrong` | a stage depends on work a later stage builds, or a phase leaves the repository incoherent | a parallel mark that could be added |
| `layering` | a work phase with two or more internals stages does not open with its `skeleton+interfaces` stage, or a stage plan-check warns `small-stage` for could merge with a stage it shares a file or contract with, or a stage whose plan-check needs lines or candidates show a split meeting phase-guide.md's rule that drops every part a tier (recommend that split) | a stage you would split or merge by taste |
| `model-table` | `models.md` is not the selector's output for `models-available.json`, or is stale against `models.json` | |
| `load-fact-wrong` | a brief's `load` fact is false about the code, or leaves out a reasoning or thinking item the code and model-selection.md show holds | an item you would add by taste |
| `over-specified` | a brief dictates code: function bodies, expressions, statement order, private helpers | precise interfaces, routes, formats or rules |

Examples (from an unrelated feature, login rate limiting):
- Valid `requirement-uncovered`: spec §3 "limits apply per address and per
  user name"; no stage limits by user name (02.1 behaviour covers address
  only).
- Not a finding: "02.1 should say which data structure holds the counts"
  (internal; the builder's choice).

## Now or at build time

Mark each finding with when it must be dealt with:

- `now`: the plan's shape is wrong, or later work would be built on the
  mistake: the approach, the phase split or order, a contract or decision
  other stages or phases use, a spec goal or requirement lost, a departure
  unrecorded, a trust boundary, the model table, a `load-fact-wrong` finding
  whose fix changes the stage's route. The planner fixes it and
  a new round follows.
- `build`: the mistake stays inside one stage and the build settles it
  anyway: the phase's prepare run, which checks every brief against the
  code before building and corrects its `load` facts, or the stage's
  builder. For example a detail of one brief that the code contradicts, a
  missing load fact, an over-specified brief. The planner records it
  in that phase's `notes` and does not start a new round for it.

When unsure, mark it `now`.

## Report

List findings, most serious first. For each:

- **Type:** one of the types above.
- **When:** `now` or `build`.
- **Where:** phase folder and stage, or `plan.json`.
- **Problem:** what is wrong or missing.
- **Evidence:** the spec or design section with the words quoted, or
  `path:line` in the code, and the plan text that says otherwise.
- **Fix at:** the highest level it should be fixed (which phase and which
  contract or decision), and the recommended change: the better
  alternative.

Then, briefly, anything you noticed that is not a finding type, such as a
recorded departure you disagree with.

End with one line: `Verdict: ready` if there are no `now` findings, or
`Verdict: not ready` with the count of `now` findings. If the same area keeps
failing across rounds, say so: the design there may be unsettled and need
the user.

Do not edit any files.
