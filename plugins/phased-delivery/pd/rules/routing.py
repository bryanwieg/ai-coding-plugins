"""The routing request of each role: what a call asks of model selection.

Pure: no file, process or clock access.
"""

ROLES = ("build", "fix", "review", "top", "pass")


def request(role: str, needs: dict, steps: dict, premium_cap: float) -> dict:
    """The route request for role (one of ROLES): the needs of its load, steps up or down the ladder and the
    premium dollar cap from the weekly Fable record."""
    raise NotImplementedError("request: built by 04.4")
