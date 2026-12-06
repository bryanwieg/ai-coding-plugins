# Architecture reviewer directions

Review plan.json, the level 1 plan, against the spec.

## Inputs

The driver fills in these lines, each present when it applies:

- Layer: `architecture`
- Spec: the specification's path
- Plan folder: the plan folder's path

## Output

One JSON object matching the call's schema: `findings`, each with its type,
when (`now` for a revise before level 2, `build` for the phase's notes), phase,
stage or null, evidence and recommendation; an empty list when there is
none. Edit no file.
