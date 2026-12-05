"""The per-model tally of implement-in-phases commit trailers, as stage-stats.sh's awk counted them."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import re

# one commit's fields in git log's order: trailers by key, and the commit's subject and short hash
FIELDS = ("Stage", "Fixes-Stage", "Model", "Effort", "Attempt", "Tokens", "Earlier-Attempt", "Tool", "subject", "hash",
          "Seconds", "Beyond-Pack", "Test-Runs", "Plan", "Output-Tokens", "Model-Seconds")
NUMBER = re.compile(r"[0-9]+")
# entries from before Seconds have no "<N>s" word before the why
TIMED = re.compile(r"(?:[0-9]+|\?)s")


@dataclass
class Tally:
    """Per (model, effort) row, its counts; plus the tools, the reruns and the fixes with the row that built them."""
    rows: dict = field(default_factory=lambda: defaultdict(Counter))
    tools: dict = field(default_factory=dict)
    builder: dict = field(default_factory=dict)
    first_try: set = field(default_factory=set)
    by_id: dict = field(default_factory=dict)
    reruns: list = field(default_factory=list)
    fixes: list = field(default_factory=list)


def records(log: str) -> list[dict]:
    """The commits of git log's output, one line each, their fields kept apart by 0x1F."""
    # split("\n"), not splitlines(): that also splits at the 0x1E between Earlier-Attempt entries
    return [dict(zip(FIELDS, line.split("\x1f") + [""] * len(FIELDS))) for line in log.split("\n")]


def key(model: str, effort: str) -> tuple[str, str]:
    return model or "?", effort or "default"


def tally(commits: list[dict]) -> Tally:
    """The tally of commits, newest first as git log gives them."""
    t = Tally()
    for c in commits:
        if c["Stage"]:
            _stage(t, c)
        if c["Fixes-Stage"]:
            _fix(t, c)
    _settle(t)
    return t


def _settle(t: Tally) -> None:
    """Match each fix to the stage it fixes: by its Plan's stage, without a Plan by stage id alone."""
    fids = [(f["Plan"], f["Fixes-Stage"]) if f["Plan"] else t.by_id.get(f["Fixes-Stage"]) for f in t.fixes]
    t.fixes = [{**f, "builder": t.builder.get(fid)} for f, fid in zip(t.fixes, fids)]
    for k in filter(None, (f["builder"] for f in t.fixes)):
        t.rows[k]["fixes"] += 1
    fixed = set(fids)
    for sid, k in t.builder.items():
        if sid in t.first_try and sid not in fixed:
            t.rows[k]["clean"] += 1


def _add(row: Counter, name: str, unknown: str, value: str) -> None:
    """Add a whole-number trailer value to row's name, or count it as unknown."""
    row.update({name: int(value)} if NUMBER.fullmatch(value) else {unknown: 1})


def _measures(row: Counter, c: dict) -> None:
    _add(row, "spent", "unknown", c["Tokens"])
    _add(row, "secs", "untimed", c["Seconds"])
    _add(row, "beyond", "unbeyond", c["Beyond-Pack"])
    _add(row, "runs", "unruns", c["Test-Runs"])
    if NUMBER.fullmatch(c["Output-Tokens"]) and NUMBER.fullmatch(c["Model-Seconds"]):
        row.update(outt=int(c["Output-Tokens"]), msecs=int(c["Model-Seconds"]))


def _stage(t: Tally, c: dict) -> None:
    k = key(c["Model"], c["Effort"])
    row = t.rows[k]
    if c["Tool"]:
        t.tools[k] = c["Tool"]
    sid = (c["Plan"], c["Stage"])
    row["stages"] += 1
    t.builder[sid] = k
    t.by_id[c["Stage"]] = sid
    attempt = c["Attempt"] or "1"
    if attempt == "1":
        row["first"] += 1
        t.first_try.add(sid)
    _measures(row, c)
    if NUMBER.fullmatch(c["Tokens"]):
        row.update(built=int(c["Tokens"]), counted=1)
    for entry in c["Earlier-Attempt"].split("\x1e") if c["Earlier-Attempt"] else []:
        _earlier(t, {"stage": c["Stage"], "by": k, "attempt": attempt}, entry)


def _earlier(t: Tally, accepted: dict, entry: str) -> None:
    """Count one Earlier-Attempt entry, 'MODEL EFFORT TOKENS [<N>s] WHY', of the accepted build against its own
    model's row."""
    words = entry.split() + [""] * 4
    f = key(words[0], words[1])
    row = t.rows[f]
    row["failed"] += 1
    _add(row, "spent", "unknown", words[2])
    if NUMBER.fullmatch(words[2]):
        row["wasted"] += int(words[2])
    timed = bool(TIMED.fullmatch(words[3]))
    _add(row, "secs", "untimed", words[3][:-1] if timed else "")
    why = re.sub(r"^(?:[^ ]* *){%d}" % (3 + timed), "", entry, count=1)
    t.reruns.append({**accepted, "earlier": f, "tokens": words[2], "why": why})


def _fix(t: Tally, c: dict) -> None:
    k = key(c["Model"], c["Effort"])
    if c["Tool"]:
        t.tools[k] = c["Tool"]
    _measures(t.rows[k], c)
    t.fixes.append({**c, "by": k})
