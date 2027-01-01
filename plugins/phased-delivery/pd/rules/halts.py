_NEXT_TEXT = """
revise-failed: Read the detail (the reviser's report and plan-check.py's errors, or build-check.py start's
  refusal), correct the stage files by revising.md or clean the working tree, then rerun.

escalated: The reviser says the problem is above this phase: settle it with the user in the spec, the design or
  the plan, revise the stage files to match, then rerun.

revise-capped: The stage was revised twice for failures in this run, or the reviser found nothing to change
  after a used-up ladder: go through its attempts and its brief with the user, revise the brief and raise its
  revision, then rerun.

builder-stopped: Read the builder's report: correct the brief it could not build and raise its revision, then
  rerun.

brief-changed: A brief changed without a higher revision: raise the stage's revision or restore the brief, then
  rerun.

record-changed: A model call changed a record, which only the scripts write; the driver has already restored it.
  Check that step's directions, named in the detail, with the user, then rerun.

models-stale: Rerun select-models.py on models-available.json as model-selection.md says, then rerun.

session-only: Build, record and commit the stage in the session before rerunning: a rerun restores uncommitted
  stage files.

build-error: The build failed for a reason that is not the model's (sign-in, service): clear the cause in the
  detail, then rerun. When the detail names paths to restore, first recover them from the kept backup folder it
  names.

stalled: A model call was stopped as stalled and its edits were undone: read the stall.md named in the detail
  first, then act on its What to check section, then rerun.

review-capped: The review call stopped at its cost cap, so there is no usable review file for that pass: tell
  the user, and rerun when they agree; the review runs again.

review-invalid: Delete any saved review file named as invalid in the detail, then rerun. The driver discards
  rejected phase review replies from the active review path and keeps them in their call folders.

plan-gap: A review finding is a gap in the plan: revise the stage files by revising.md to cover it, then rerun.

question: A review finding is a question: answer it with the user, revise the plan by revising.md if the answer
  needs it, then rerun; the driver marks the finding answered.

fix-failed: The fix for a review finding failed: revise the stage's brief and raise its revision so the driver
  rebuilds it, or settle the finding with the user, then rerun.

practice-unresolved: A stage's measured findings, named in the detail, were not resolved by its builds and
  revisions: revise the whole plan once by revising.md for them, then rerun; if it halts so again, stop: the
  user reviews the run and the skill. A review fix whose fixer named a decision of its phase does not halt so when
  the reviser confirms that decision and changes nothing: its findings are noted.

suite-failed: build.json's suite still fails after the review's fixes: revise the brief of the stage at fault
  and raise its revision, or with the user commit a repair or set suite to '', then rerun.

brief-failed: A stage's brief did not pass plan-check in three tries: read the problems in the detail, settle their
  cause with the user in the spec, the design or the stage's outline, then rerun; the brief is written again.

brief-questions: A brief call asked the questions in questions.json: answer them with the user, put the answers in
  the spec, the design or the stage's outline, then rerun; the brief is written again.

dependency: A stage the detail names builds on, or is ordered after, a stage that is not committed: build and
  commit that stage first, or correct the builds_on or order by revising.md, then rerun.

no-tool: Both tools are unavailable and neither has a return time. Apply a fix named in the detail, then rerun.

curate-failed: The curator's edits were undone: settle the cause in the detail, then rerun to call it again.

suite-slow: The suite speed-up failed. Read its cause in phase.json's record.speed_ups. Make the suite fit the
  240-second limit with the user, then commit or remove the pending edits named in the detail before the rerun.
"""
_ENTRIES = (e.split(": ", 1) for e in _NEXT_TEXT.strip().split("\n\n"))
NEXT: dict[str, str] = {k: " ".join(v.split()) for k, v in _ENTRIES}

# What the session does about each plan halt before rerunning the driver.
PLAN_NEXT = {
    **NEXT,
    "questions": "A planning call asked the questions in questions.json: answer them with the user, put the answers "
                 "in the spec or the design, then rerun; the layer that asked is called again. When an answer to an "
                 "outline's question changes an entry of plan.json, change that entry with the user first.",
    "plan-failed": "plan.json, or its revise after the architecture review, did not pass its gate in three tries "
                   "and one step-up try, or the reviewer's check of the fresh revise still held a verdict `not "
                   "resolved` or `upheld` or a new finding: read the problems, or the findings with the reviewer's "
                   "verdicts, in the detail, settle their cause with the user in the spec or the design, then rerun.",
    "outline-failed": "A phase's outline, or its revise after the outline review, did not pass its gate in three "
                      "tries and one step-up try, three outline reviews asked for a plan.json change, or the "
                      "reviewer's check of the fresh revise still held a verdict `not resolved` or `upheld` or a new "
                      "finding: read the problems, or the findings with the reviewer's verdicts, in the detail, "
                      "settle their cause with the user in the spec, the design or plan.json, then rerun.",
    "spec-format": "Fix the items or sections of the spec that the detail names, then rerun.",
    "spec-verdicts": "For each item listed for the session, change the spec as the verdict says, or dispute the "
                     "verdict once with an indented line `Dispute: \"copied words\"` in the item, quoting the user's "
                     "words or a rule. For each item listed for the user, ask the user and put the answer in the "
                     "spec. Then rerun.",
    "spec-review-failed": "The spec reviewer's answer failed its check three times: read the problems in the detail, "
                          "fix their cause, then rerun.",
}
