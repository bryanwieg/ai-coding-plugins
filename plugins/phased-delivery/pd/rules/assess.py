import itertools
import math
import re

from pd.data.plan import RecordedPhase
from pd.rules.load import needs_arg
from pd.rules.routing import PLAN_PERCENT

TOC = re.compile(r"(\d+)\. (.+) \(line (\d+)\)")  # a context.md table of contents line


def _attempts(s):
    return s["record"].get("attempts", [])


def first_build(s: dict) -> dict | None:
    return next((a for a in _attempts(s) if not a["fix"]), None)


def clean(s: dict) -> bool:
    first = first_build(s)
    reworked = any(a["fix"] or a.get("origin") == "stage-repair" for a in _attempts(s))
    return first is not None and first["result"] == "accepted" and not reworked


def headings_read(text: str, reads: list[tuple]) -> list[str]:
    """reads holds (first, last) line ranges. Sections come from the table of contents, since a handoff in the
    file may hold a '## ' line of its own."""
    toc = map(TOC.fullmatch, itertools.takewhile(bool, text.splitlines()[2:]))
    listed = [m.groups() for m in toc if m]
    starts = [int(line) for _, _, line in listed]
    ends = [s - 1 for s in starts[1:]] + [math.inf]
    return [f"## {n}. {title}" for (n, title, _), a, z in zip(listed, starts, ends) if _overlaps(reads, a, z)]


def _overlaps(ranges, a, z):
    return any(x <= z and y >= a for x, y in ranges)


def load_body(rows: list[dict], phases: list[RecordedPhase], rate: float) -> list[str]:
    """rate is Fable's weekly percent per dollar."""
    by_name = _grouped(rows, _routed_name)
    pairs = list(itertools.chain.from_iterable([f"### {name}", "", *map(_row_line, group), ""]
                                       for name, group in by_name.items()))
    return [*pairs, _rate_line("Clean first builds by highest need", rows, _highest_need),
            _rate_line("Clean first builds by routed name", rows, _routed_name), "", *_fable_lines(phases, rate)]


def _grouped(rows, key):
    groups = {}
    for row in rows:
        groups.setdefault(key(row), []).append(row)
    return groups


def _row_line(row):
    found = row["load"]
    dims = ", ".join(f"{k} {v}" for k, v in found["dims"].items()) if found else "unknown"
    needs = needs_arg(found["needs"]) if found else "unknown"
    turn = "unknown" if row["first_turn"] is None else f"{row['first_turn']} tokens"
    size = "unknown" if row["inputs"] is None else f"{row['inputs']} characters"
    read = "unknown" if row["context_read"] is None else ", ".join(row["context_read"]) or "none"
    return (f"- {row['stage']}: dims {dims}; needs {needs}; {row['pair']}; "
            f"{'clean' if row['clean'] else 'not clean'}; first turn {turn}; inputs {size}; context.md read: {read}")


def _highest_need(row):
    return str(max(row["load"]["needs"].values())) if row["load"] else "unknown"


def _routed_name(row):
    return row["name"] or "unknown"


def _rate_line(head, rows, key):
    groups = sorted(_grouped(rows, key).items())
    return f"{head}: " + ", ".join(f"{k} {_clean_of(g)}" for k, g in groups)


def _clean_of(group):
    return f"{sum(r['clean'] for r in group)} of {len(group)}"


def _fable_lines(phases, rate):
    used = {ph.id: rate * _premium_usd(ph) for ph in phases}
    share = PLAN_PERCENT / len(phases)
    return [*(f"- Premium weekly percent, phase {pid}: {p:.2f} of its share {share:.2f}" for pid, p in used.items()),
            f"- Premium weekly percent, plan: {sum(used.values()):.2f} of its share {PLAN_PERCENT:.2f}"]


def _premium_usd(ph):
    """A call of unknown cost counts its cap, as the driver charges it."""
    tried = itertools.chain.from_iterable(map(_attempts, ph.stages.values()))
    return sum(_charged_cost(x) for x in [*tried, *ph.rec.get("runs", [])] if x.get("premium"))


def _charged_cost(x):
    return x["cost"] if x.get("cost") is not None else x.get("cap") or 0


def rates_learned(runs: list[list[dict]], current: dict) -> dict:
    """{percent_per_usd, fable_weight} from runs, each a list of call facts {readings, cost, premium}; a rate with
    nothing to learn from keeps its current value."""
    weight = current["fable_weight"]
    week = [_run_week(run, weight) for run in runs]
    calls = [(c["premium"], _change(c["readings"], "five_hour"), c["cost"]) for c in itertools.chain.from_iterable(runs)]
    fable = [(d, usd) for f, d, usd in calls if f and d is not None]
    other = [(d, usd) for f, d, usd in calls if not f and d is not None]
    per_usd = _ratio([(d, usd) for d, usd in week if d is not None])
    fable_rate, other_rate = _ratio(fable), _ratio(other)
    return {"percent_per_usd": current["percent_per_usd"] if per_usd is None else per_usd,
            "fable_weight": weight if fable_rate is None or other_rate is None else fable_rate / other_rate}


def _change(readings, window):
    """The window's first-to-last change in percent; None with one reading or a reset between."""
    seen = [r[window] for r in readings if window in r]
    return seen[-1][0] - seen[0][0] if len(seen) > 1 and seen[0][1] == seen[-1][1] else None


def _ratio(pairs):
    """None when the (change, dollars) pairs give nothing to learn from."""
    usd = sum(u for _, u in pairs)
    rate = sum(d for d, _ in pairs) / usd if usd else None
    # a rate of 0 would leave the week's percent per dollar dividing by it
    return rate if rate and rate > 0 else None


def _run_week(run, weight):
    change = _change(list(itertools.chain.from_iterable(c["readings"] for c in run)), "seven_day")
    dollars = sum(c["cost"] * (weight if c["premium"] else 1) for c in run)
    return change, dollars
