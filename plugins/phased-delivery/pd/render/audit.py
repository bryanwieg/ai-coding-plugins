"""The audit report audit.py prints."""

# the report's ## section titles, in order; the audit-practice skill names them
SECTIONS = ("Hotspots", "Findings", "Not measured")


def audit_report(result: dict, count: int) -> str:
    """The Markdown report of result: its first count hotspots with their review lines, every finding by file, then
    what was not measured."""
    del result, count  # mock until 03.2 fills it; the audit holds pd to no unused parameter
    raise NotImplementedError("pd.render.audit.audit_report")
