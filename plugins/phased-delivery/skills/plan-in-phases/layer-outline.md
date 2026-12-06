# Level 2: phase outline directions

## Your layer

Write one phase's outline: its phase brief and its stages, each with kind, files, provides, uses, load facts and candidate answers.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `outline`
- Phase: the phase's number, NN
- Plan folder: the plan folder's path
- Spec: the specification's path
- Design: the design document's path
- Problems: the outline check's lines of the previous answer, on a retry, each followed by one JSON bullet per item
- Findings: the outline review's `now` findings, on a revise, each followed by one JSON bullet per item

## What to settle

## Known failures

## Output

One JSON object matching the call's schema: `phase`, the phase brief, and
`stages`, each an `id` (NN.n) and its outline brief; or `questions`, each
with its options, a recommendation and why. The driver writes the files; edit
no file.
