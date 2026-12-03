"""The gate of a phase's stages: the start state, the record of each attempt and run, the checks, rejection,
the stage commit, the premium spend and the phase's finish, as build-check does them."""


class Gate:
    """The gate of the phase in phase_dir, in the git repository at top: git a pd.effects.system.Git, runner its
    Runner, and measurer the measurer of a stage's change."""

    def __init__(self, top: str, phase_dir: str, git, runner, measurer):
        self.top = top
        self.phase_dir = phase_dir
        self.git = git
        self.runner = runner
        self.measurer = measurer

    def start(self) -> None:
        """Validate the phase and write HEAD and the paths already changed into its record; on resume add the
        paths changed since."""
        raise NotImplementedError("Gate.start")

    def record(self, args) -> dict:
        """Log an attempt, or a review, prepare or revise run, from args (record's options); gate an attempt.
        The printed line: {stage, attempt, result, outside, checks, measured}."""
        raise NotImplementedError("Gate.record")

    def checks(self, sid: str) -> int:
        """Run stage sid's checks and measure its change, printing each; 0 when all pass and nothing is high."""
        raise NotImplementedError("Gate.checks")

    def reject(self, sid: str, why: str) -> None:
        """Mark stage sid's accepted, uncommitted attempt rejected for why."""
        raise NotImplementedError("Gate.reject")

    def commit(self, sid: str, suffix: str, trailers: list[str]) -> str:
        """Commit stage sid's changed files with its trailers and the extra trailers; the commit."""
        raise NotImplementedError("Gate.commit")

    def spend(self) -> float:
        """The phase's premium spend."""
        raise NotImplementedError("Gate.spend")

    def finish(self, stopped: bool) -> None:
        """Set the built commit unless stopped, re-render and commit the plan directory."""
        raise NotImplementedError("Gate.finish")
