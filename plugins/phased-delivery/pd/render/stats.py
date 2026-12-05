"""The work report's Markdown: the table of work by model, its Reruns and its Fixes after acceptance.

Per model and effort: Stages it built and accepted; First try, of those accepted on the stage's first dispatch; Clean,
first try and never fixed after; Failed tries, its attempts rerun; Fixes needed, later commits fixing a stage it built;
Tokens spent and Time (minutes) over its builds, failed tries and fixes; Beyond pack and Test runs over its builds and
fixes; Wasted, tokens of its failed tries; Per stage, build tokens per accepted stage; Out tok/s, output tokens per
second of model time over its builds and fixes recorded with both.
"""

from collections import Counter

from pd.rules.stats import Tally

# format contract: the skills name the report's heading and columns
TITLE = "Work by model"
COLUMNS = ("Model", "Effort", "Tool", "Stages", "First try", "Clean", "Failed tries", "Fixes needed", "Tokens spent",
           "Time", "Beyond pack", "Test runs", "Wasted", "Per stage", "Out tok/s")


def render(rev_range: str, t: Tally) -> str:
    """The report of t for rev_range, its model rows sorted by model then effort."""
    rows = sorted(t.rows.items())
    total = sum((r for _, r in rows), Counter())
    reruns = [f"- {x['stage']} accepted from {' '.join(x['by'])} on attempt {x['attempt']}; earlier "
              f"{' '.join(x['earlier'])} ({x['tokens']} tokens): {x['why']}" for x in t.reruns]
    return "\n".join([
        f"## {TITLE}", "", f"Range `{rev_range}`: {total['stages']} accepted stages, {len(t.fixes)} later fixes.", "",
        _cells(COLUMNS), _cells(["---"] * len(COLUMNS)),
        *(_cells([*k, t.tools.get(k, "-"), *_counts(r), _per_stage(r), _rate(r)]) for k, r in rows),
        f"| **All** | | | {' | '.join(_counts(total))} | | {_rate(total)} |", "",
        "### Reruns", "", *(reruns or ["None."]), "",
        "### Fixes after acceptance", "", *(map(_fix, t.fixes) if t.fixes else ["None."])]) + "\n"


def _cells(cells) -> str:
    return "| " + " | ".join(cells) + " |"


def _tok(n, unknown: int) -> str:
    return f"{n} (+{unknown} unknown)" if unknown else str(n)


def _counts(r: Counter) -> list[str]:
    """The cells from Stages to Wasted, which the All row shares."""
    s = r["stages"]
    return [str(s), f"{r['first']}/{s}", f"{r['clean']}/{s}", str(r["failed"]), str(r["fixes"]),
            _tok(r["spent"], r["unknown"]), _tok(f"{r['secs'] / 60:.1f}", r["untimed"]),
            _tok(r["beyond"], r["unbeyond"]), _tok(r["runs"], r["unruns"]), str(r["wasted"])]


def _per_stage(r: Counter) -> str:
    return str(r["built"] // r["counted"]) if r["counted"] else "n/a"


def _rate(r: Counter) -> str:
    return str(r["outt"] // r["msecs"]) if r["msecs"] else "n/a"


def _fix(f: dict) -> str:
    built = " ".join(f["builder"]) if f["builder"] else "outside this range"
    return (f"- {f['Fixes-Stage']} (built by {built}): {f['subject']}; by {' '.join(f['by'])}, "
            f"{f['Tokens'] or 'unknown'} tokens [{f['hash']}]")
