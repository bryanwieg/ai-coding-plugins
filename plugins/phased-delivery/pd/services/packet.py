"""The stage packet, the only plan text a builder is given, and the relocation of moved citations."""


def packet(plan_dir: str, sid: str, repo: str | None = None) -> str | None:
    """The stage packet of sid (a docs stage's holds every outcome); None when sid is not a stage."""
    return None


def relocate(plan_dir: str, phase: str, repo: str, base: str | None) -> tuple[int, list[str], list[str]]:
    """Rewrites the moved code_read citations of phase's stages with no attempt; exit, stdout and stderr lines."""
    raise NotImplementedError
