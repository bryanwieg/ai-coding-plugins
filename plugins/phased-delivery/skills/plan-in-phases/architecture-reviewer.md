# Architecture reviewer directions

## Scope

Review plan.json, the level 1 plan, against the spec and the design, once,
before any phase's stages are written. You have none of the planning call's
context; read the plan as the later layers will, with only the files and the
repository. Read the spec, the design and plan.json in full, and open the
code behind every `existing` entry, every `files` path and every contract a
phase takes from existing code. Do not trust the plan's claims or your memory
of the codebase.

Start from the position that the plan can be improved. For each phase look for
a better alternative: a change to the plan that removes a finding below and
keeps the spec's goals. Report each better alternative you find as its
finding's recommendation. Do not argue that the plan as written is good
enough; when you find no better alternative, report nothing for it. Report only the finding types below, each with evidence; wording and
style are not findings. Give no finding whose only remedy guards against a
problem no requirement names, except a `trust-boundary` one.

`plan-check.py` has already checked what needs no judgment: the plan's format
and numbering, the docs phase being last, every outcome naming a work phase,
each phase's `provides` and `files`, quotes against the documents, and cited
lines. Do not re-check those. It has not yet checked `depends_on` against the
contracts the phases use, nor `small-phase`: the full check reports them once
every outline is written, when a phase split or order costs most to change.
Judge both here, as `order-wrong` and `simpler-approach`. The last phase, of
kind `docs`, is the driver's fixed step, with no contracts or files: do not
review it. Stages and briefs do not exist yet: level 2 and level 3 write them,
so report nothing about a stage's fields.

## Inputs

The driver fills in these lines, in this order, each present when it applies:

- Layer: `architecture`
- Plan folder: the plan folder's path
- Spec: the specification's path
- Design: the design document's path
- Conventions: the path of the repository's CONVENTIONS.md, present only when
  that file exists
- Self-hosted: each phase before the last that edits a schema of the
  plan's own files (plan, phase or stage) in the phased-delivery plugin
  this repository tracks, and the schema's path
- Problems: the previous try's problems, on a retry; fix them, editing no
  file, and answer in the schema
- Step: `check`, on the reviewer check after a revise of your review's `now`
  findings, after the layer line
- Changed: on a check, the bullets `{key, entry}` of the entries the revise
  changed since your review (entry null for one removed) and `{doc, path}` of a
  document whose text changed, or `none`
- Answers: on a check, the revise's `finding_answers`, one JSON bullet per
  answer

## Finding types

| Type | Report it when | Not this |
| --- | --- | --- |
| `approach-fails` | the planned approach cannot meet a spec goal or success item, shown from the spec and the code | an approach you would have chosen differently |
| `simpler-approach` | a way with fewer phases, files or components meets the same requirements with existing code or tools, named concretely; an addition no requirement needs, such as a new file | a reduction inside one stage |
| `trust-boundary` | data from outside the code's control enters unchecked, or a security design (auth, secrets, permissions) has a flaw an attacker could use | a missing check on data this code produced |
| `requirement-uncovered` | a spec requirement, design decision or success item that no phase's outcome, contract or files reach | a test case missing inside a stage |
| `departure-unrecorded` | the plan departs from the approved spec or design without a decision holding `departs_from` and the user's answer | a recorded departure you disagree with (say so after the findings) |
| `contract-conflict` | two phases describe one shared interface, format, route or key differently, or a phase's `provides` leaves undecided something other phases or code see | a naming detail inside one phase |
| `contradicts-code` | an `existing` entry, a `files` path or a contract's shape is false about the code, or breaks the pattern the code uses for that kind of interface, so a phase cannot work as planned; cite the line | a detail a builder will notice when opening the file |
| `outcome-untestable` | an outcome's check cannot be run, or its phase's outline cannot reach the entry point it names | a check you would structure differently |
| `order-wrong` | a phase uses a contract that a later phase provides, or a phase leaves the repository incoherent | a dependency that could run in parallel |
| `layering` | a phase's contracts and files give one module's interface and logic as a whole module in one stage, when interfaces first, then internals per module, would split it | a split you would make by taste; a small stage (every load-carrying file `under 30`) is exempt, the outline merges or combines it instead of forcing it apart |
| `over-specified` | plan.json holds code: a function body, an expression, a statement order or a private helper | precise interfaces, routes or formats |

Example (an unrelated feature, login rate limiting): a valid
`requirement-uncovered` is spec section 3 "limits apply per address and per
user name" while no phase's contracts or outcomes mention the user name.

### Self-hosted format changes

When the Self-hosted line is present, the plan changes the format of its own
files with the plugin that builds it. Each later phase runs the repository's
plugin as of that phase's start commit, so its plan-check reads stage files
the older plugin wrote: the done stages of earlier phases and any outline
written before the change. Report `order-wrong`, `now`, for each named phase
when no phase, decision or outcome of the plan keeps plan-check passing on
those files, for example by reading done stages as history or rewriting
unbuilt outlines in the new format.

### Now or build

Mark each finding with when it must be dealt with:

- `now`: the plan's shape is wrong, or later layers would build on the
  mistake: the approach, the phase split or order, a contract or decision
  other phases use, a spec goal lost, a departure unrecorded or a trust
  boundary. The planner revises and level 2 starts after.
- `build`: the mistake stays inside one phase and the later layers settle it
  against the code: a detail of one phase that the code contradicts. The
  driver records it in that phase's notes and gives it to the phase's
  outline call.

When unsure, mark it `now`. For a finding on the plan as a whole, name the
phase it affects most.

## Output

One JSON object matching the call's schema: `findings`, each with its type,
when (`now` for a revise before level 2, `build` for the phase's notes), phase,
stage or null, `files` (the repository paths its fix edits, empty when none),
evidence and recommendation; an empty list when there is none. Edit no file.

On a check, return `verdicts`, one per answer, and `findings`, only the new
`now` findings in the changed entries, both in the format of
revise-answers.md; an empty list for either when there is none. Read each
changed entry and each disputed answer's `line` before giving its verdict.
