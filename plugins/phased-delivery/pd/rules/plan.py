"""The structure of a plan: its stages in order, their positions, contracts, outcome tests and status."""


def flatten(phases: list[tuple[dict, dict | None, dict]]) -> dict:
    """Stage id -> stage file with phase and file added, in plan order."""
    raise NotImplementedError


def build_positions(stages: dict) -> dict[str, int]:
    """Each stage's build position; a parallel stage shares its partner's position."""
    raise NotImplementedError


def registry(stages: dict) -> list[dict]:
    """Each provided contract with provided_by and users."""
    raise NotImplementedError


def outcome_rows(stages: dict) -> list[dict]:
    """Each outcome test: outcome, test, written_in, passes_from."""
    raise NotImplementedError


def phase_status(record: dict, stages: dict) -> str:
    """The status of the phase with record and stages."""
    raise NotImplementedError


def stage_lines(brief: dict) -> str:
    """The stage's lines bucket: under 30, 30-150 or over 150."""
    raise NotImplementedError
