"""Model routing for the driver: the pair of each call, the Fable cap and the weekly Fable record."""
from pd.effects.system import Git


class Routing:
    """Routes the calls of one run over plan_dir's models-available.json, with the routing table at table (None
    for the plugin's), the Fable checks lifted when allow_fable, and the feed's notes in the work folder."""

    def __init__(self, plan_dir: str, phase_dir: str, table: str | None, allow_fable: bool, work: str):
        self.plan_dir = plan_dir
        self.phase_dir = phase_dir
        self.table = table
        self.allow_fable = allow_fable
        self.work = work

    def stale(self) -> str | None:
        """Why models.md no longer matches models-available.json and the table, or None when it does."""
        raise NotImplementedError("Routing.stale: built by 04.5")

    def premium_cap(self) -> float:
        """The premium dollar cap from the weekly Fable record."""
        raise NotImplementedError("Routing.premium_cap: built by 04.5")

    def route(self, role: str, needs: dict, request: dict) -> dict:
        """The pair for role with needs and request, as select-models.py route prints it."""
        raise NotImplementedError("Routing.route: built by 04.5")

    def charge(self, pair: dict, cost: float, stage: str) -> None:
        """Charges a premium pair's cost for stage to the weekly Fable record."""
        raise NotImplementedError("Routing.charge: built by 04.5")


def stage_load(brief: dict, git: Git, base: str, inputs: str, found=None) -> dict:
    """{dims, needs}: the load of a build of brief from base with the prompt inputs, or of a fix of the found
    findings, whose change lines come from them."""
    raise NotImplementedError("stage_load: built by 04.5")
