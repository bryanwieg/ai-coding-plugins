"""The context pack of a list of stages: their cited code, sections and changes since a base commit."""

PACK_CAP = 80000


def pack(plan_dir: str, sids: list[str], repo: str, base: str, cap: int = PACK_CAP,
         function_context: bool = False) -> str:
    """The context pack of those stages; ValueError for a stage not in the plan or a failing git."""
    raise NotImplementedError
