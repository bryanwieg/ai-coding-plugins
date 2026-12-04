"""The checks of one stage or phase file, and the problem every check reports."""

WARNINGS = {"checks-scope", "code", "length", "other", "order-hint", "over-limit", "script-tests", "spec-numbers"}


def problem(file: str, where: str, kind: str, msg: str) -> dict:
    """A problem as plan-check prints it; a kind in WARNINGS is a warning, any other an error."""
    return {"file": file, "where": where, "kind": kind, "msg": msg,
            "level": "warning" if kind in WARNINGS else "error"}


def stage_problems(sid: str, s: dict, ids: set[str], docs: dict[str, str]) -> list[dict]:
    """The problems of stage sid's brief; ids are the plan's decision ids, docs the normalized spec and design."""
    raise NotImplementedError


def phase_problems(file: str, brief: dict, ids: set[str]) -> list[dict]:
    """The problems of a phase file's brief."""
    raise NotImplementedError


def revision_problems(sid: str, s: dict) -> list[dict]:
    """The problems of a brief changed since its revision was built."""
    raise NotImplementedError


def spec_number_problems(spec: str, stages: dict, outline: bool) -> list[dict]:
    """A warning for each number of the spec's tables or inline code that no brief holds."""
    raise NotImplementedError
