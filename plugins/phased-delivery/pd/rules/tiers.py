"""Tier routing over models.json's rows: the row each call takes, whether tier 0 takes its fast row, and the
highest needs of a phase's stages.

Pure: no file, process or clock access. A row's ratings meet a need at or below them.
"""

from pd.rules.load import NEEDS


def choose(rows: list[dict], role: str, needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    """The row role takes for needs and request among the offered rows, tier 0's fast row when fast, and why."""
    del role, needs, request, fast  # shortcut: mock body, until 01.2 writes the rules
    return rows[0], "scaffold"


def tier0_fast(used: float | None, resets_at: float | None, now: float) -> bool:
    """Whether tier 0 may take its fast row: the week's weekly used percent and reset time at now."""
    del used, resets_at, now  # shortcut: mock body, until 01.2 writes the rules
    return False


def highest(needs: list[dict]) -> dict:
    """The highest of each need across needs."""
    del needs  # shortcut: mock body, until 01.2 writes the rules
    return dict.fromkeys(NEEDS, 0)
