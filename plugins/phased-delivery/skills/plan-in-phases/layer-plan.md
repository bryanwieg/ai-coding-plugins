# Level 1: plan directions

## Your layer

Write plan.json: the outcomes, the cross-phase decisions, the phases and each phase's contracts and files.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `plan`
- Plan folder: the plan folder's path
- Spec: the specification's path
- Design: the design document's path
- Problems: the plan-check lines of the previous answer, on a retry, each followed by one JSON bullet per item
- Findings: the architecture review's `now` findings, on a revise, each followed by one JSON bullet per item

## What to settle

## Known failures

## Output

One JSON object matching the call's schema: `plan`, the whole plan.json; or
`questions`, each with its options, a recommendation and why, when the spec
leaves a choice open. The driver writes the files; edit no file.
