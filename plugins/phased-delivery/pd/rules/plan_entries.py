"""The plan's entries as a planning session saw them: their hashes, the ones changed since, their Changed input
lines, and the layer session a re-entry continues.

Pure: no file, process or clock access.
"""


def entry_hashes(plan: dict, outlines: dict[str, dict], docs: dict[str, str]) -> dict[str, str]:
    """sha256 of each entry's JSON or doc's text, keyed `phase NN`, `Dn`, `On`, `NN.n`, `outline NN`, `spec`,
    `design`."""
    return {}


def changed_entries(seen: dict[str, str], now: dict[str, str]) -> list[str]:
    """The keys whose hash differs or that one side lacks, sorted."""
    return []


def changed_lines(plan: dict, outlines: dict, phase: str | None, keys: list[str], docs: dict) -> list[str]:
    """The Changed input lines for keys, cut to phase's slice and outline; all of them for None."""
    return []


def layer_session(planning: dict, layer: str, phase: str | None, now: float) -> dict | None:
    """The last run of layer for phase that left a session, when its `ended` is under 3000 s before now."""
    return None
