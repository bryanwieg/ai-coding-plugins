"""The driver's loop: reads a phase's state, asks pd.rules.driver for the next action and carries it out."""

NOT_BUILT = "the driver is not built yet: run run-phase.py"


def run(ctx) -> int:
    """Builds ctx's phase; 0 built, 10 halted. ctx: the command's parsed arguments."""
    print(f"Halt: not-built at run\n  {NOT_BUILT}")
    return 10
