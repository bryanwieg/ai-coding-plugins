"""The brief the driver writes itself for a small outline stage, without a brief call."""


def is_small(brief: dict) -> bool:
    """True when every `files` entry that carries load has `lines` `under 30`."""
    return False


def driver_brief(outline: dict, items: list[dict], rules: list[dict], test_command: str | None) -> dict | None:
    """The full brief of an outline with its checks and item answers; None when an item cannot be answered."""
    return None
