"""The repository audit: every listed non-test file measured as new, its hotspots ranked and, with a pair,
reviewed by the structure and reuse passes."""


def audit(top: str, settings: dict, hotspots: int, pair: dict | None) -> dict:
    """{findings, not_measured, hotspots, reviews}: reviews only with a pair, one list of lines per hotspot."""
    del top, settings, hotspots, pair  # mock until 03.2 fills it; the audit holds pd to no unused parameter
    raise NotImplementedError("pd.services.audit.audit")
