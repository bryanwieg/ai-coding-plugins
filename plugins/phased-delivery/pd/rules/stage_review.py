def review_items(brief: dict, pairs: list[dict]) -> list[dict]:
    """{id, kind, evidence} per pair of similar_functions and per brief item; kind is similar, behaviour, contract or
    done_when. An id is letters then a number (`^[a-z]+[0-9]+$`), the same on every call for one brief and pair list."""
    return []


def answer_problems(answers: list[dict], ids: list[str]) -> list[str]:
    """One line per id missing from answers, repeated in them or not in ids; empty when every id has one answer."""
    return []


def review_step(found: dict[str, dict], files: list[str], revised: bool) -> tuple[str, list[str]]:
    """(commit, repair, revise, restore or question, the ids of the findings it concerns); found is {id: finding}, and
    revised says the stage had its one revision, after which restore stands in for revise."""
    return "commit", []


def repair_step(answers: list[dict], passed: bool, revised: bool) -> str:
    """commit, revise or restore; passed is the gate's result, revised as in review_step."""
    return "commit"
