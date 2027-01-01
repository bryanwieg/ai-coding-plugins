# Grill the spec and design

Before sizing or phasing anything, interview the user about the specification
and design until you both understand them the same way. Planning then rests
on what the user means, not on what the documents happen to say.

- Walk the design's decision tree branch by branch. Resolve the decisions
  other decisions depend on first.
- Ask one question at a time. Give your recommended answer and why, with the
  options when there are real alternatives.
- Research here follows the questions: before each question, and before
  you raise a concern, read the code it turns on, and give the `path:line`
  with it. If reading the code can answer a question, read the code instead of
  asking. Ask only what the code cannot settle: intent, priorities, scope,
  trade-offs, and behavior the documents leave open.
- Push on the weak spots: vague requirements, unstated edge cases and
  failure behavior, what is out of scope, how success is judged, what
  existing behavior and data must keep working, and anything the code shows
  differs from the design. When the change alters a stored format, settle what
  happens to the records already written in the old one.
- When a decision rests on an outside tool's behavior that only its
  documentation shows, try it before the user approves the decision if one
  command or one model call can show it; otherwise say that it is untried.
- Ask for the smallest version of the change: the one with the fewest new
  parts that still gives every outcome the user needs. Record what is left out.
- Do not ask about what the planner decides (file layout, stage split,
  internal structure) unless the spec or design constrains it.

Raise your own concerns too, not only questions. If you see a security
problem, a fundamental architectural flaw, an approach that will not meet the
spec's goals, or a way to meet them with fewer files, components or steps, say so directly: what the
concern is and the evidence (code you read, a concrete failure case). Then
ask why the user chose this approach. They may know something you do not, or
you may see something they missed. Discuss it together until you can both
state the reason and you agree which way is better: theirs, yours, or a third option
neither started with. Change your view when their reasons hold; keep making
your case while they do not. The user makes the final call. Record the
concern, the reasoning and the outcome in the specification, or in the design
when it changes the design. Do not raise concerns about taste or style.

Leave the grill with the change's purpose written as a few observable
outcomes: what a user can do or see afterwards that they could not before,
and what no longer goes wrong ("running X on Y writes Z", "a lapsed plan no
longer hangs the build"). Each outcome must be checkable by running the
program. One that cannot be turned into a test means the goal is not yet
understood: keep asking. These outcomes become the plan's `outcomes` (see
[plan-format.md](../../shared-guidance/plan-format.md)), and each phase's test step writes its tests
from them.

Stop when no question or concern is left whose answer would change the plan.
A change to 1 or 2 files may need only a few questions; ask none just to fill the step.

Record the user's request and each answer word for word in the
specification's section `The user's words`. Record what follows from them
where planning will use it: as an item of the specification's `Outcomes` or
`Decisions`, or in the design when it changes the design. Mark each outcome
and decision `user` when the user asked for it or chose it, and `session` when
you added it, in the format of "Write the specification" in
[SKILL.md](SKILL.md). An item that neither the user's words nor a rule of the
project's instruction files needs is cut before planning, so leave it out. The
planning calls read those two documents and nothing of this conversation.
