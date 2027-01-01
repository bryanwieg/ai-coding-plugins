# Revising the plan

Plans are revised, not defended. A review, a later phase's planning or
implementation may show that an earlier decision, up to the architecture, is
wrong. Then change it, alter it or drop it, however much of the plan that
touches; do not build on a decision known to be wrong.

The plan is its JSON: `plan.json`, each phase folder's `phase.json` and its
stage files. Every revision edits the `brief` parts of the JSON and reruns
`scripts/plan-check.py`, which checks the plan again against the code as it
now is and renders `plan.md` and each `phase.md`. Never edit the rendered
files, and never write a `record`; the build scripts own those.

For a phase run that printed `plugin: repo at <commit>`, use
`<plan dir>/runs/<phase folder name>/plugin-<commit>/scripts/plan-check.py`
for that revision. Use the commit the driver printed. If the
snapshot is missing, stop and report the missing checker. Never edit a
record to satisfy a different version of the schema.
For other runs use the installed checker.

The implementer prepares the next phase before building it (see
implement-in-phases), rechecking that phase's open assumptions against the
code as it now is. When a review or implementation finds work the plan does
not cover or a decision that does not hold:

1. Re-read the code as it is now, including what earlier stages built, before
   changing anything in the plan.
2. Separate the missing definition from the proposed code fix.
3. Find the highest level affected and update the owning phase and its peers
   there; do not tack a cleanup stage onto the end when an earlier contract is
   what is wrong.
4. Recheck built stages the change affects. Plan the rework of built code
   by revising those stages' briefs in place, not by adding cleanup stages:
   a built stage whose brief has a higher `revision` than the one it was
   built at is reopened, and is rebuilt against the new brief as a fix. Add
   a stage file, numbered after the phase's existing ones, only for work
   that belongs to no existing stage. The exception is splitting an
   `internals` stage that reached its budget or holds two behaviours into
   `internals` stages numbered after the phase's last, the stage ordered
   after it re-pointed to the last new one; the split keeps the stage's
   contracts, divided among the new stages (revise-guide.md, "Split an
   internals stage"). Never split a stage of another kind.
5. Raise `revision` by one in the brief of every stage whose brief you
   changed, whatever the change, prose included: `plan-check.py` reports a
   brief that changed since it was built without a higher `revision`.
   Recheck its `load` facts against the changed brief: they set its needs
   (model-selection.md, "The five dimensions").
6. Rerun `plan-check.py <plan dir> --repo <repo>` (with `--phase NN` to
   limit the repository checks to the phase about to be built) and fix
   every error.
7. When the change touches architecture or a contract other phases use,
   review the affected phases again before building on them. A rerun of
   `run-plan.py` does not review a `phase.json` or stage file edited by hand:
   it reviews a phase only after its own outline call.
   - **No stage of the phase has a `record` with a commit or an attempt:**
     make the change in the spec, the design or the phase's own `plan.json`
     entries, and rerun `run-plan.py --size full`. When the phase's `plan.json`
     entries changed, it outlines the phase again and reviews it. The new
     outline replaces the phase's stage files, hand edits included.
   - **Any stage has one:** never rerun `run-plan.py` for the phase, as the new
     outline would delete its records. Give a new agent
     [outline-reviewer.md](outline-reviewer.md), the plan folder, the phase
     number and the spec, and settle each finding it returns before building.
8. Never widen a stage to absorb the fix, or rewrite the plan to excuse
   unplanned edits. A split (step 4) narrows stages; it does not widen
   one.
9. A test that a `tests` stage's brief requires changes only through a
   revision: when a review finds such a test wrong or missing, revise that
   stage's brief and raise its `revision` (step 5); never leave it to the
   phase's test step.
10. If the change contradicts the approved spec or design, ask the user.

Replace text that is no longer true; record why in the phase's `notes`
(`phase.json`). Git holds the history.

## Older plans

`plan-check.py` reports a plan of an older format with one error and
checks nothing else. To convert format 1 to 2:

1. Set `"format": 2` in `plan.json`.
2. When the plan has no `build.json`, write it from the project's
   instructions: their paths, the commit subject annotation and the
   trailers the plan's commits already carry, except one that names a model
   or tool as author, such as `Co-Authored-By`.
3. Give each `files` entry `lines`, estimated from the brief and the code,
   and drop the stage-level `lines`.
4. Replace each `model_basis` with a `load` section: the facts
   "What to settle" in [outline-format.md](../../shared-guidance/outline-format.md) lists for
   `load`, and a `target` on every behaviour item.
5. Split each stage over the weight budget of 12 ("What to settle" in
   [outline-format.md](../../shared-guidance/outline-format.md), `files`).
6. Raise `revision` by one in every stage whose brief changed.
7. Run `plan-check.py` and fix what it still reports; this also brings a
   plan from an earlier plugin version up to the current schema.
