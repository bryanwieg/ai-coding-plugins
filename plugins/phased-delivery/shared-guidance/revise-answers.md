# Revise answers and check verdicts

The answers a revise after a review gives to the review's findings, and the
verdicts the reviewer check gives to those answers. The driver gates the
answers by script and records both in `planning.json`.

## Finding ids

The driver gives each finding of a review an id when it stores the review;
a reviewer returns its findings without one.

- `AR<n>`: a finding of the architecture review, such as `AR1`.
- `OR<NN>-<n>`: a finding of phase NN's outline review, such as `OR02-1`.

`n` counts from 1 over the review's findings. The new findings of a check
continue the count of the review they check. A Findings bullet of a
review's finding holds its `id`; a file request's bullet (type
`files-request`) holds none and takes no answer.

## Entry keys

An entry is one part of the plan the driver hashes to find what changed:
`phase NN` (a phase of plan.json), `Dn` (a decision), `On` (an outcome),
`outline NN` (phase NN's phase brief), `NN.n` (a stage's brief), and the
documents `spec` and `design`. A changed entry is one whose content differs
from what the review read.

## finding_answers

A revise after a review returns, beside its draft part, the top-level
`finding_answers`: one item for each `now` finding its Findings line lists,
and no other. Each item is `{id, answer, entries, line}`:

- `id`: the finding's id.
- `answer`: `changed` when the revise changed the plan to resolve the
  finding, or `disputed` when the finding is false.
- `entries`: for `changed`, the keys of the entries the revise changed for
  this finding, at least one; for `disputed`, `[]`.
- `line`: for `disputed`, the `path:line` of the repository line, spec line
  or design line that shows the finding is false; for `changed`, `""`.

The driver's gate fails the revise, with a problem naming the finding's id,
when a `now` finding has no item, when an entry of a `changed` answer is not
a changed entry, when a `disputed` answer has no `line`, or when no step of
the revise's session since the review made a completed read of a repository
file outside the plan folder that the finding lists in `files`. A read is a
successful use of the Read tool or of a supported shell reader (for Codex, the
forms in [codex.md](../skills/plan-in-phases/codex.md)); naming a file, as
`echo` or a listing does, reads nothing.

Credit carries only across tries of one session: a retry that resumes it need
not read a file again, while a new session, a moved call or a step-up reads
each listed file itself. A listed file that the revise's tool may not read
halts the run `build-error` before the revise is called.

A revise for findings marked `plan`, or for file requests the driver could
not list, returns no `finding_answers`.

## verdicts

The reviewer check is a step with `- Step: check` after the layer line. It
is given the changed entries and the revise's answers, and returns the
top-level `verdicts` and `findings`, both required, either may be `[]`.

`verdicts` holds one item per answer, `{id, verdict, reason}`:

- `id`: the answered finding's id.
- `verdict`: for a `changed` answer, `resolved` when the changed entries
  remove the finding, else `not resolved`; for a `disputed` answer,
  `withdrawn` when the cited line shows the finding is false, else `upheld`.
- `reason`: the entry or line read and what it shows, in one or two
  sentences.

`findings` holds only new `now` findings in the changed entries, in the
review's finding format; a finding the review already made is a verdict, not
a new finding.

With every verdict `resolved` or `withdrawn` and no new finding, planning
goes on. Otherwise a fresh revise, a new session given the findings and the
verdicts, answers them in the same format, and the check runs once more; a
verdict still `not resolved` or `upheld`, or a new finding, halts planning.
