# Level 1: plan directions

Write plan.json: the outcomes, the cross-phase decisions, the phases and each phase's contracts and files.

## Inputs

The driver fills in these lines, each present when it applies:

- Layer: `plan`
- Spec: the specification's path
- Plan folder: the plan folder's path
- Problems: the plan-check lines of the previous answer, on a retry
- Findings: the architecture review's `now` findings, on a revise

## Output

One JSON object matching the call's schema: `plan`, the whole plan.json; or
`questions`, each with its options, a recommendation and why, when the spec
leaves a choice open. The driver writes the files; edit no file.
