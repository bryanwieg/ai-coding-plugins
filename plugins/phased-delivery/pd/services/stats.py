"""The work report of a range of implement-in-phases commits, from the trailers git log prints for it."""

from pd.effects.system import Runner
from pd.render.stats import render
from pd.rules.stats import FIELDS, records, tally

PLACEHOLDERS = {"subject": "%s", "hash": "%h"}


def _placeholder(name: str) -> str:
    # Earlier-Attempt entries hold commas, so 0x1E keeps them apart
    separator = "%x1E" if name == "Earlier-Attempt" else "%x2C"
    return PLACEHOLDERS.get(name, f"%(trailers:key={name},valueonly,separator={separator})")


FORMAT = "%x1F".join(map(_placeholder, FIELDS))


def work_report(top: str, rev_range: str) -> tuple[str, str]:
    """The report for rev_range in the repository top, and git's stderr text; a range git cannot read reports none."""
    log = Runner().run(["git", "log", f"--format={FORMAT}", rev_range], top)
    return render(rev_range, tally(records(log.out))), log.err
