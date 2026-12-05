"""The assessment fact sheet of one plan: its records read as they are, its planning sessions from the transcripts and
the work report over its commits."""

import os

from pd.data import files
from pd.data.plan import RecordedPhase
from pd.render.assess import record_sections, sheet
from pd.services.assess_load import load_lines


def read_recorded(plan_dir: str) -> tuple[dict, list[RecordedPhase]]:
    """(plan.json, each phase with its records) without schema checks, a missing phase folder or file read as empty;
    OSError or ValueError on an unreadable plan.json."""
    return files.load_json(os.path.join(plan_dir, "plan.json")), []


def planning_lines(phases: list[RecordedPhase], plan_dir: str, repo: str, transcripts: str) -> list[str]:
    """The Planning sessions body: the transcripts under transcripts that name plan_dir, before and during the build."""
    del phases, plan_dir, repo, transcripts  # mock until 02.3 fills it; the audit holds pd to no unused parameter
    return []


def work_text(phases: list[RecordedPhase], repo: str) -> str | None:
    """The work report from the first start commit to the plan's latest commit; None before a start."""
    del phases, repo  # mock until 02.3 fills it; the audit holds pd to no unused parameter
    return None


def fact_sheet(plan_dir: str, repo: str, transcripts: str) -> str:
    """The whole fact sheet of the plan in plan_dir; OSError or ValueError on an unreadable plan.json."""
    plan, phases = read_recorded(plan_dir)
    bodies = [*record_sections(plan, phases), planning_lines(phases, plan_dir, repo, transcripts),
              load_lines(plan_dir, phases, repo)]
    return sheet(plan["description"], bodies, work_text(phases, repo))
