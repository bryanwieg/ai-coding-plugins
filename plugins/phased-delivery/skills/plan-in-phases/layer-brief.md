# Level 3: stage brief directions

## Your layer

Write one stage's full brief from its outline, against the code as it is now.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `brief`
- Phase: the phase's number, NN
- Stage: the stage's id, NN.n
- Plan folder: the plan folder's path
- Stage file: the stage's outline file, which the brief replaces
- Plan-check problems: the plan-check lines of the previous answer, on a retry, each followed by one JSON bullet per item

## What to settle

## Known failures

## Output

One JSON object matching the call's schema: `brief`, the stage's whole
brief; or `questions`, each with its options, a recommendation and why. The
driver writes the stage file; edit no file.
