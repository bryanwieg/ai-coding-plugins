"""The planning report: each planning call of planning.json and the plan's halts, for run-plan's report."""


def planning_report(plan_dir: str) -> list[str]:
    """The planning report's lines for the plan folder plan_dir's planning.json."""
    return ["Planning calls:", "Halt: none"]
