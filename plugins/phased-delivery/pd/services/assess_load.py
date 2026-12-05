"""The fact sheet's Load and routing facts, and the Fable week's rates relearned from the plans' call folders."""

from pd.data.plan import RecordedPhase


def load_lines(plan_dir: str, phases: list[RecordedPhase], repo: str) -> list[str]:
    """The Load and routing body: each stage's first build with its load, clean rates and Fable's weekly percent."""
    del plan_dir, phases, repo  # mock until 02.4 fills it; the audit holds pd to no unused parameter
    return []


def relearn_rates(plan_dirs: list[str]) -> None:
    """Relearns the Fable week's percent_per_usd and fable_weight from the call folders of plan_dirs' runs into
    fable-week.json."""
    raise NotImplementedError(plan_dirs)  # mock until 02.4 fills it
