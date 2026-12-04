"""The planning-mode score of a change: its parts' weights, sizes and reach, and the mode they give."""

MAX_TERMS, MAX_FILES_PER_TERM = 5, 10


def reach(n: int) -> float:
    return 1


def score(parts: list[dict], open_questions: list, unresolved: list) -> tuple[str, float, list[dict], list[str]]:
    """The mode, the total, one row per part and the reasons a floor raised the mode."""
    return "direct", 0, [], []


def mode_of(total: float) -> str:
    return "direct"


def bounds(form: dict, parts: list[dict]) -> dict:
    """The lowest and highest total a sketch allows, and the mode if both give the same."""
    return {"mode": None, "low": 0, "high": 0, "parts": [], "reasons": []}


def plan_parts(plan: dict, phases: list[dict]) -> list[dict]:
    """One part per stage of the plan's phases, its kind and changed names from its provides and the existing names."""
    return []
