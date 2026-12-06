# Level 3: stage brief directions

Write one stage's full brief from its outline, against the code as it is now.

## Inputs

The driver fills in these lines, each present when it applies:

- Layer: `brief`
- Spec: the specification's path
- Plan folder: the plan folder's path
- Phase: the phase's number, NN
- Stage: the stage's id, NN.n
- Problems: the plan-check lines of the previous answer, on a retry

## Output

One JSON object matching the call's schema: `brief`, the stage's whole
brief; or `questions`, each with its options, a recommendation and why. The
driver writes the stage file; edit no file.
