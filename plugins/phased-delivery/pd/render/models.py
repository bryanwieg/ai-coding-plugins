"""models.md: the table rows the tool offers, the pick of each role, and the table's fingerprint."""


def render_models(rows: list[dict], fingerprint: str, picks: dict) -> str:
    """The models.md text of the offered rows, the picks by role and the table's fingerprint."""
    del rows, fingerprint, picks  # shortcut: mock body, until 01.3 writes the renderer
    return "# Models\n"
