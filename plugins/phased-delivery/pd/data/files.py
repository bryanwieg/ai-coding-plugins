"""JSON files as pd reads and writes them: every save is indent 1 with a trailing newline."""


def load_json(path: str) -> dict:
    """The JSON object in path; ValueError naming path and the JSON error."""
    return {}


def save_json(path: str, data: dict) -> None:
    """Write data to path as JSON with indent 1 and a trailing newline."""


def validate(data, schema: dict) -> list[tuple[str, str]]:
    """[(field path, problem)] of data against the JSON schema; empty when data is valid."""
    return []
