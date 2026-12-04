"""The repository search of the planning-mode estimate: the files that mention a term and the reach of each part."""


def locate(terms: dict, repo: str, skip: str | None = None) -> list:
    """One {term, files, more} per term: the repository files that mention it."""
    return []


def check_form(form: dict, repo: str, sketch: bool = False) -> list[dict]:
    """The problems of a form or sketch beyond its schema."""
    return []


def with_reach(form: dict, repo: str, skip: str | None = None) -> list[dict]:
    """The form's parts, each with the users of its changed names outside its files."""
    return []


def rescore(plan_dir: str, repo: str) -> dict:
    """The summary of the score of a written plan: one part per stage."""
    return {"mode": None, "total": None, "parts": [], "reasons": []}

