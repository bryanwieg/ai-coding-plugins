"""Helper candidates: the modules of a repository imported from 3 or more other directories that no registry
helper names and no reference glob matches."""


def helper_candidates(top: str, listed: list[str], settings: dict) -> list[dict]:
    """[{module, importers, draft: {name, rules, interface: {where, shows}}}] of the listed non-test files, sorted by
    module."""
    return []
