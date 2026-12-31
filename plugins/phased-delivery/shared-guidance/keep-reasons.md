# Keep reasons

What each reason for answering a `top-step` candidate `keep` means. A reason
holds only when all of its definition is true in the code you opened.

- `one contract`: the stage provides exactly one contract, and every non-test
  file it lists defines that contract or calls it.
- `atomic change`: for every way to split the stage's files in two, committing
  one part alone makes an existing check or caller that you can name fail.
- `security boundary`: the stage changes a check on permissions, secrets or
  untrusted input, and splitting it would leave a commit in which that input
  or action is reachable unchecked.
