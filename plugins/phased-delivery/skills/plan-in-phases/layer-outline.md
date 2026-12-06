# Level 2: phase outline directions

Write one phase's outline: its phase brief and its stages, each with kind, files, provides, uses, load facts and candidate answers.

## Inputs

The driver fills in these lines, each present when it applies:

- Layer: `outline`
- Spec: the specification's path
- Plan folder: the plan folder's path
- Phase: the phase's number, NN
- Problems: the outline check's lines of the previous answer, on a retry
- Findings: the outline review's `now` findings, on a revise

## Output

One JSON object matching the call's schema: `phase`, the phase brief, and
`stages`, each an `id` (NN.n) and its outline brief; or `questions`, each
with its options, a recommendation and why. The driver writes the files; edit
no file.
