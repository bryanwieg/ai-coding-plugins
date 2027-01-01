# Level 2: phase outline directions

## Your layer

Write one phase's outline, the second of three layers: the phase brief and
its stages, each with kind, files, provides, uses, load facts, the outcome
tests and the answers to plan-check's needs lines. Level 1 settled the phase's
contracts and files in plan.json; level 3 writes each stage's goal, context,
behaviour, checks and the rest of its brief later, against the code as it is
then. Write none of those here. Read the code the phase's files and contracts name, since the
load facts you record are checked against it.

The phase's name, kind, contracts and files come from plan.json and are not
changed here; a stage uses them as given. When the outline needs one changed,
stop and ask under Output.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `outline`
- Phase: the phase's number, NN
- Plan folder: the plan folder's path
- Plan slice: one line of JSON with the plan's `goal` and `why`, this phase's
  entry in plan.json in full, the decisions that list this phase or `all`, the
  phase's outcomes, `existing`, and each other phase's number, name, kind,
  `depends_on` and `provides`; read plan.json or a stage file only for what it
  lacks
- Spec: the specification's path
- Design: the design document's path
- Conventions: the path of the repository's CONVENTIONS.md, present only when
  that file exists
- Size: on a quick run, the quick limits: the work phase has at most 3
  stages, in any order; plan-check refuses more
- Changed: on a resumed call, the bullets `{key, entry}` of entries changed since the last step (entry null for one
  removed) and `{doc, path}` of a document whose text changed, or `none`; a resumed call carries no Plan slice or
  Spec line
- Problems: the outline check's lines of the previous answer, on a retry, each followed by one JSON bullet per item
- Verdicts: on a fresh revise, the reviewer check's verdicts on the previous revise's answers, one JSON bullet
  `{id, verdict, reason}` each; answer each finding again in `finding_answers`
- Findings: the architecture review's `build` findings for this phase, on every outline call, the outline review's `now` findings on a revise, and the outline review findings marked `plan` and this outline's own file requests (type `files-request`) whose `files` a plan revise moved into this phase: give each such path to the stage that edits it, each followed by one JSON bullet per item; a review's finding holds its `id`

The outline call answers in two steps of one session. The draft, from the
lines above, returns `phase` and `stages`. When the routing candidates that
hold for the written outline are left unanswered by their stages' `answers`,
the driver marks the draft drafted and sends an items step: its input is the
line `- Step: items` after the layer, then an Items line listing each such
candidate as a `c` item, one JSON bullet each, with the `stage` it holds for
and the candidate's name as its `rule`. The items step returns the top-level
`answers` part, one `{stage, candidate, answer, reason}` per listed item, its
answer as under "Needs and answers" in outline-format.md; the driver adds each to that stage's
`answers` and drops an entry naming a stage or candidate it did not list. It
may also return `phase` and `stages`, which then replace the draft. A draft
with no unanswered candidate gets no items step and is gated as it stands.

## Research for this layer

Research before you split the phase into stages. This layer reads one phase
to the unit: each function, class or block the phase changes, whole, and the
code it relies on.

Every turn re-reads the whole conversation, so each costs as much as
everything above it. Send the tool calls that do not need each other's output
in one message: every file the inputs already name, and every search whose
term you already know. Start a new turn only for a call whose input depends on
output you have not seen yet.

1. Open every path in the phase's `files`, list what it defines, and read whole
   each unit the phase changes.
2. For each of those units, find its references and read its call sites
   outside the phase's files: at most 10 per unit, one from each calling
   file before a second from any. What you find there is the stage's
   `relies_on` and the `semantics` it touches.
3. For `pattern`, look for code that does the same kind of work with the same
   called names: in the same file, then the same directory, then the
   repository. Write `null` only after all three.

A stage's kind sets what its load facts need read:

| Kind | Read |
| --- | --- |
| `skeleton` | the entry point that will reach the new files, and how an existing file of the same role is wired in (its imports and where it is registered) |
| `interfaces` | each caller of each contract: what it passes and what it does with the result |
| `internals` | the whole body the stage replaces or extends, and what each caller expects of it: return values, errors and order |
| `integration` | every reference to the path, option or format the stage retires, and the code that selects between old and new |
| `docs` | each documentation file beside the built code it describes |

What each field takes from the research:

- `assumptions`: `verified` only with a `path:line` you read in this session;
  anything else is `open`, with how and when it is checked.
- `load`: each `where` is a range you read, not a line a search returned.
- An `answers` entry of `keep`: its `reason` is exactly one of `one
  contract`, `atomic change` or `security boundary`, and the code you opened
  meets its definition in keep-reasons.md; when none is met, split.

The draft step does the research. The items step and a retry continue the
same session: use what you already read, and open only what the items or the
Problems lines name. On Findings, open what each finding cites first. On a
quick run a reviewer reads the outline after you only when an answer in it
is `keep`.

## Output

One JSON object matching the call's schema: `phase`, the phase brief, and
`stages`, each an `id` (NN.n) and its outline brief, from the draft;
`answers`, from the items step; or `questions`, each
with its options, a recommendation and why. A revise for the outline review's
`now` findings also returns `finding_answers`, one answer per finding by its
`id`, in the format of revise-answers.md. The driver writes the files; edit
no file.

Give every file in the phase to at least one stage. A brief holds only the
fields outline-format.md names, and each object is JSON, never a string of JSON.

When the phase needs a file its `files` in plan.json do not list, return
`files_request` instead of `phase` and `stages`: each `{"path", "action",
"lines", "why"}`, the path, how the phase changes it (`create`, `edit` or
`delete`), the lines it adds or rewrites there (`under 30`, `30-150` or
`over 150`) and why the phase must change it. Never ask a question for it:
the driver lists the paths in the phase's files, then calls this outline
again with the requests among its Findings. Ask `questions` only for what the spec and
the design leave open.
