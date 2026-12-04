"""The checks of a whole plan: plan.json and what its stage files say to each other."""


def plan_problems(plan: dict, stages: dict, present: set[str], scope: str | None, outline: bool,
                  suite: str) -> list[dict]:
    """The problems of the plan; present holds the plan's paths that exist in the repository."""
    raise NotImplementedError
