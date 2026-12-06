# Outline reviewer directions

Review one phase's outline: its candidate answers, kept facts and interfaces-first shape.

## Inputs

The driver fills in these lines, each present when it applies:

- Layer: `outline-review`
- Spec: the specification's path
- Plan folder: the plan folder's path
- Phase: the phase's number, NN

## Output

One JSON object matching the call's schema: `findings`, each with its type,
when (`now` for a revise of the outline, `build` for the phase's notes),
phase, stage or null, evidence and recommendation; an empty list when there
is none. Edit no file.
