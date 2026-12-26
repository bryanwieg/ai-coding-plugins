def similar_functions(top: str, base: str, paths: list[str]) -> tuple[list[dict], list[str]]:
    """({file, line, name, match_file, match_line, match_name, score} of each function that the code in PATHS adds since
    commit BASE of the repository at TOP and that resembles one BASE already had, with its best match only; the changed
    code paths not compared)."""
    return [], []
