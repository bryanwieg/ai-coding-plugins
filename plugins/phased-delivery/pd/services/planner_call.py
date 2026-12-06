"""One planning call: a claude -p call with the planning guides as its system prompt and the layer's JSON schema,
on read-only tools, its repository changes outside the plan folder undone."""

import os

from pd.data.plan import SKILLS

# D9: the same prefix in the same order for every planning call, so the calls share the prompt cache
PLANNING_GUIDES = tuple(os.path.join(SKILLS, "plan-in-phases", name) for name in (
    "layer-plan.md", "layer-outline.md", "layer-brief.md", "architecture-reviewer.md", "outline-reviewer.md"))


def planner_call(ctx, ask: dict, pair: dict) -> dict:
    """Run ask's planning call ({layer, phase, stage, inputs}) at pair; {exit, result, output, tokens, cache_read,
    cost, seconds, outside}. Reads only ctx.plan_dir, top, work, git, models, clock and routing."""
    raise NotImplementedError("planner_call: 03.2")
