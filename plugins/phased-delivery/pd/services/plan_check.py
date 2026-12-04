"""Check a plan and render its plan.md and phase.md files."""

from typing import NamedTuple

from pd.effects.system import Git


class Checked(NamedTuple):
    """A check's problems, the files it rendered and the documents whose quotes it checked."""

    problems: list[dict]
    rendered: list[str]
    quotes: list[str]


def check(plan_dir: str, repo: str, docs: dict[str, str | None], outline: bool, scope: str | None) -> Checked:
    """Check the plan in plan_dir against repo and docs, the spec and design paths, and render it when clean.

    OSError for an unreadable spec or design.
    """
    return Checked([], [], [])


def check_phase(plan_dir: str, repo: str, phase: str) -> tuple[int, list[str]]:
    """The exit and the printed lines of a check of the plan limited to phase."""
    raise NotImplementedError


def phase_bases(git: Git, phases: list[tuple[dict, dict | None, dict]]) -> dict[str, str | None]:
    """Each phase's start_commit, else HEAD; None for each outside a git repository."""
    raise NotImplementedError


def with_loads(git: Git, phases: list[tuple[dict, dict, dict]], nums: list[str]) -> list:
    """The phases, each stage of those in nums with dims, its load dimensions at its phase's base."""
    raise NotImplementedError


def render_plan(plan_dir: str) -> list[str]:
    """Re-render plan.md and every phase.md from the JSON as it is, without checks; the paths written."""
    raise NotImplementedError
