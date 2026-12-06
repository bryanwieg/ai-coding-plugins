# Outline reviewer directions

## Scope

Review one phase's outline: its candidate answers, kept facts and interfaces-first shape.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `outline-review`
- Phase: the phase's number, NN
- Plan folder: the plan folder's path
- Spec: the specification's path
- Design: the design document's path

## Finding types

## Output

One JSON object matching the call's schema: `findings`, each with its type,
when (`now` for a revise of the outline, `build` for the phase's notes),
phase, stage or null, evidence and recommendation; an empty list when there
is none. Edit no file.
