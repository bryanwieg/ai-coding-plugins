# Architecture reviewer directions

## Scope

Review plan.json, the level 1 plan, against the spec.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `architecture`
- Plan folder: the plan folder's path
- Spec: the specification's path
- Design: the design document's path

## Finding types

## Output

One JSON object matching the call's schema: `findings`, each with its type,
when (`now` for a revise before level 2, `build` for the phase's notes), phase,
stage or null, evidence and recommendation; an empty list when there is
none. Edit no file.
