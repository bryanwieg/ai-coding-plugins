"""report.md of a driver call, rendered from its checked report.json for people."""


def report_text(kind: str, report: dict) -> str:
    """report.md's text for a checked report of kind: its result or verdict, reason and every files[].path."""
    raise NotImplementedError("report_text: 01.3 renders report.md")
