"""plan.md and phase.md of a plan."""

from pd.render.inputs import bullets, decision_line  # noqa: F401  shared with the call inputs, not copied


def render_stage(sid: str, s: dict, plan: dict, stages: dict, proves: dict) -> list[str]:
    """The lines of stage sid's section of phase.md; s carries dims, its load dimensions."""
    raise NotImplementedError


def render_phase(ph: dict, pj: dict, found: dict, plan: dict, stages: dict) -> str:
    """phase.md of the phase."""
    raise NotImplementedError


def render_overview(plan: dict, phases: list, stages: dict) -> str:
    """plan.md."""
    raise NotImplementedError


def check_lines(stages: dict, commands: list[str]) -> list[str]:
    """The lines of each check command, with its last measured time."""
    raise NotImplementedError
