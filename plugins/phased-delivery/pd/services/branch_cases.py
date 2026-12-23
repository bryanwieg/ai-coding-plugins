"""The surviving new test cases of a branch or a phase, charged to the commits that added them."""

from pd.effects.system import Git


def phase_charges(git: Git, base: str, tip: str) -> dict[str, dict[str, int]]:
    """Each commit's phase folder, `""` for none, to {selector: surviving new cases} from base to tip. A phase without
    surviving cases keeps its key. Raises RuntimeError on count failure."""
    return {}


def open_charges(git: Git, start: str, phase: str, paths: list[str]) -> dict[str, int]:
    """The phase's surviving new cases by selector since start, the uncommitted paths counted as its own. Raises
    RuntimeError on failure."""
    return {}
