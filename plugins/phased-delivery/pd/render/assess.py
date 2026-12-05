"""The assessment fact sheet's Markdown: its title and its ## sections in order, an empty section as None."""

from pd.data.plan import RecordedPhase
from pd.render.stats import TITLE

# format contract: the assess skill names the fact sheet's sections
SECTIONS = ("Plan", "Time", "Tokens by role", "Failures", "Halts", "Revisions", "Review findings", "Process feedback",
            "Planning sessions", "Load and routing", TITLE)


def record_sections(plan: dict, phases: list[RecordedPhase]) -> list[list[str]]:
    """The bodies of Plan, Time, Tokens by role, Failures, Halts, Revisions, Review findings and Process feedback."""
    del plan, phases  # mock until 02.2 fills it; the audit holds pd to no unused parameter
    return [[] for _ in SECTIONS[:8]]


def sheet(description: str, bodies: list[list[str]], work: str | None) -> str:
    """The fact sheet of the plan described by description: each body under its section, then the work report."""
    parts = [_section(title, body) for title, body in zip(SECTIONS, bodies)]
    return f"# Assessment facts: {description}\n\n" + "\n\n".join([*parts, work or _section(TITLE, [])]) + "\n"


def _section(title, lines):
    return f"## {title}\n\n" + ("\n".join(lines) if lines else "None.")
