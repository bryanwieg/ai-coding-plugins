# Brief reviewer directions

## Scope

Review all stage briefs of one phase together, once, after the last one is
written and before any stage is built. Each brief was written on its own, and
the plan's checks compare contract names, not behaviour. Your task is to find
where the briefs do not fit each other, and to answer the phase's open items.
You only report: edit no file.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `brief-review`
- Phase: the phase's number, NN
- Plan folder: the plan folder's path
- Plan slice: one line of JSON with the plan's `goal` and `why`, this phase's
  entry in plan.json in full, the decisions that list this phase or `all`, the
  phase's outcomes, `existing`, and each other phase's number, name, kind,
  `depends_on` and `provides`
- Stage files: the path of each stage file of the phase
- Open items: the phase's assumptions and notes still to be checked, as a JSON
  array of `{id, text}`, present only when there is one
- Conventions: the path of the repository's CONVENTIONS.md, present only when
  that file exists

## What to read

Read every file the Stage files line names, in full, and all of them before
judging any. Then read the code behind what two briefs share, and behind what
one brief takes from existing code, and what each open item rests on. The
stages are built in order, so what an earlier stage creates or changes is not
in the code yet: take it as that stage's brief says.

Every turn re-reads the whole conversation. Send the tool calls that do not
need each other's output in one message.

## What to compare

For each pair of stages that share a contract, a file, a piece of data or an
outcome:

- what the providing stage says it builds against what each using stage
  expects of it: shape, values, units, errors, side effects and who calls it;
- the behaviour, tests and done-when items of one against those of the other;
- what a stage changes or removes against what a later stage still relies on;
- a stage's `files` and out-of-scope items against work another brief expects
  it to do.

For each stage, check that everything its brief needs from another stage or
module is a contract in its `uses`, provided by an earlier stage or listed in
`existing`.

## Finding types

Report only these, each with evidence.

| Type | Report it when | Not this |
| --- | --- | --- |
| `contradiction` | two briefs, or a brief and a decision, cannot both be built as written: a builder following one breaks the other, or work one brief expects of another stage is in no brief | a difference in wording, or a detail only one stage sees |
| `missing-contract` | a stage needs a name, interface or format from another stage or module that neither its own `uses` and `provides` nor `existing` lists, also when another stage provides it | a private helper inside one stage |

A mistake inside one brief that no other brief or decision touches is not a
finding.

## Output

One JSON object matching the call's schema, with two lists, each empty when it
has no entry: `brief_findings` and `open_item_answers`.

Each finding has:

- `type`: one of the two above;
- `stages`: the ids of the stages concerned, such as `01.2`, at least one;
- `evidence`: what each brief says, quoted or cited, and the code line when
  the code decides it;
- `recommendation`: which briefs to change and how; say so when only
  plan.json can settle it.

`open_item_answers` has exactly one answer for each item of the Open items
line and no answer with any other id; it is empty when there is no such line.
Each answer has:

- `id`: the item's listed id;
- `verdict`: `settled` when the code or the briefs you read show that the item
  holds and no brief has to change; `change` when a brief has to change;
  `later` when only the built code can show it;
- `reason`: for `settled`, the evidence, quoted or cited; for `change`, the
  brief and the change it needs; for `later`, why the check has to wait.
