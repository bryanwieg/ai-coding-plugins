"""assess-run.py's Load and routing facts: each stage's first build with the load it was routed on, clean rates,
first-turn context and Fable's weekly percent; and the observed levels and Fable rates --observed writes."""

import datetime
import glob
import importlib.util
import itertools
import json
import math
import os
import re

import fable_week
import load
import route_call
import stream_reads
import usage_gate

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("build_check", os.path.join(HERE, "build-check.py"))
build_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_check)

MIN_BUILDS = 15  # a candidate gets observed levels only from this many first builds
MIN_AT_LEVEL = 5
CLEAN_SHARE = 0.6
OBSERVED_NEEDS = ("comprehension", "context")
FIRST_TURN = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
TOC = re.compile(r"(\d+)\. (.+) \(line (\d+)\)")  # a context.md table of contents line


def attempts(ph):
    """(stage id, attempt) of every attempt of the phase, in stage order."""
    return [(sid, a) for sid, s in ph.stages.items() for a in build_check.attempts_of(s)]


def first_build(s):
    return next((a for a in build_check.attempts_of(s) if not a["fix"]), None)


def has_commit(repo, commit):
    return bool(repo and commit and load.git(repo, "rev-parse", "--verify", "-q", f"{commit}^{{commit}}"))


def brief_load(brief, repo, base):
    """The brief's load at BASE, or None when REPO lacks BASE or load cannot measure the brief (old-schema briefs)."""
    if not has_commit(repo, base):
        return None
    try:
        return route_call.stage_load(brief, repo, base)
    except (KeyError, ValueError):
        return None


def parsed(line):
    try:
        event = json.loads(line)
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def events(path):
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []
    return [e for e in map(parsed, lines) if e]


def numbered(run):
    """(number, label, folder) of a run folder's call folders, in number order."""
    found = [(re.fullmatch(r"(\d+)-(.+)", os.path.basename(p)), p) for p in glob.glob(os.path.join(run, "*"))]
    return sorted((int(m[1]), m[2], p) for m, p in found if m)


def subfolders(folder):
    """The folders in FOLDER, by name: a plan's runs/<phase dir>/ or a phase's run folders <stamp>/, earliest first."""
    return sorted(p for p in glob.glob(os.path.join(folder, "*")) if os.path.isdir(p))


def call_folders(runs):
    """(label, folder) of the call folders under a phase's runs folder, in run then number order."""
    return [(label, p) for run in subfolders(runs) for _, label, p in numbered(run)]


def plan_runs(plan_dir):
    return [run for phase in subfolders(os.path.join(plan_dir, "runs")) for run in subfolders(phase)]


def first_folder(runs, sid):
    """The stage's earliest build call folder, or None."""
    return next((p for label, p in call_folders(runs) if label == f"build-{sid}"), None)


def first_turn(folder):
    """Input, cache creation and cache read tokens of the first answer of the call in FOLDER, or None."""
    entries = events(os.path.join(folder, "stream.jsonl")) if folder else []
    usage = next((e["message"]["usage"] for e in entries
                  if e.get("type") == "assistant" and (e.get("message") or {}).get("usage")), None)
    return None if usage is None else sum(usage.get(k) or 0 for k in FIRST_TURN)


def inputs_size(folder):
    """The characters of FOLDER's inputs.md, or None without one."""
    path = os.path.join(folder, "inputs.md") if folder else ""
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return len(f.read())


def context_read(folder):
    """The headings of FOLDER's context.md whose lines its call read, in heading order; None without context.md.
    Sections come from the table of contents, since a handoff in the file may hold a '## ' line of its own."""
    path = os.path.join(folder, "context.md") if folder else ""
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        listed = [m.groups() for m in map(TOC.fullmatch, itertools.takewhile(bool, f.read().splitlines()[2:])) if m]
    starts = [int(line) for _, _, line in listed]
    ends = [s - 1 for s in starts[1:]] + [math.inf]
    reads = context_lines(folder)
    return [f"## {n}. {title}" for (n, title, _), a, z in zip(listed, starts, ends) if overlaps(reads, a, z)]


def context_lines(folder):
    """The (first, last) line ranges of context.md that the call in FOLDER read."""
    stream = os.path.join(folder, "stream.jsonl")
    uses = stream_reads.tool_uses(stream) if os.path.isfile(stream) else []
    found = itertools.chain.from_iterable(stream_reads.tool_reads(folder, b)[0] for b in uses)
    return [(x, y) for path, x, y in found if path == "context.md"]


def overlaps(ranges, a, z):
    """Whether any (first, last) range of RANGES touches lines A to Z."""
    return any(x <= z and y >= a for x, y in ranges)


def stage_row(plan_dir, ph, sid, s, repo):
    """One stage's first build: the load it was routed on, or for records from before routing the brief's load at
    the phase's start when REPO holds that commit, else None."""
    first = first_build(s)
    base = ph.rec.get("start_commit")
    routed = first.get("routed")
    computed = None if routed else brief_load(s["brief"], repo, base)
    folder = first_folder(os.path.join(plan_dir, "runs", ph.dir), sid)
    return {"stage": sid, "name": (routed or {}).get("name"), "load": routed or computed,
            "pair": f"{first['model']} {first['effort']}",
            "clean": first["result"] == "accepted" and not any(a["fix"] for a in build_check.attempts_of(s)),
            "first_turn": first_turn(folder), "inputs": inputs_size(folder), "context_read": context_read(folder)}


def stage_rows(plan_dir, phases, repo=None):
    staged = [(ph, sid, s) for ph in phases for sid, s in ph.stages.items()]
    return [stage_row(plan_dir, ph, sid, s, repo) for ph, sid, s in staged if first_build(s)]


def grouped(rows, key):
    groups = {}
    for row in rows:
        groups.setdefault(key(row), []).append(row)
    return groups


def row_line(row):
    found = row["load"]
    dims = ", ".join(f"{k} {v}" for k, v in found["dims"].items()) if found else "unknown"
    needs = load.needs_arg(found["needs"]) if found else "unknown"
    turn = "unknown" if row["first_turn"] is None else f"{row['first_turn']} tokens"
    size = "unknown" if row["inputs"] is None else f"{row['inputs']} characters"
    read = "no file" if row["context_read"] is None else ", ".join(row["context_read"]) or "none"
    return (f"- {row['stage']}: dims {dims}; needs {needs}; {row['pair']}; "
            f"{'clean' if row['clean'] else 'not clean'}; first turn {turn}; inputs {size}; context.md read: {read}")


def highest_need(row):
    return str(max(row["load"]["needs"].values())) if row["load"] else "unknown"


def routed_name(row):
    return row["name"] or "unknown"


def rate_line(head, rows, key):
    groups = grouped(rows, key)
    return f"{head}: " + ", ".join(f"{k} {sum(r['clean'] for r in g)} of {len(g)}" for k, g in sorted(groups.items()))


def charged_cost(x):
    """A call's cost, or its cap when the cost is unknown, as the driver charges it."""
    return x["cost"] if x.get("cost") is not None else x.get("cap") or 0


def fable_lines(phases):
    rate = fable_week.percent_per_usd(fable_week.load(route_call.fable_path()))
    used = {}
    for ph in phases:
        calls = [a for _, a in attempts(ph)] + ph.rec.get("runs", [])
        used[ph.id] = rate * sum(charged_cost(x) for x in calls if x.get("premium"))
    share = fable_week.PLAN_PERCENT / len(phases)
    return [*(f"- Fable weekly percent, phase {pid}: {p:.2f} of its share {share:.2f}" for pid, p in used.items()),
            f"- Fable weekly percent, plan: {sum(used.values()):.2f} of its share {fable_week.PLAN_PERCENT:.2f}"]


def load_section(plan_dir, phases, repo):
    """The Load and routing section's lines; none when no stage has a first build."""
    rows = stage_rows(plan_dir, phases, repo)
    if not rows:
        return []
    by_name = grouped(rows, routed_name)
    pairs = sum(([f"### {name}", "", *map(row_line, group), ""] for name, group in by_name.items()), [])
    return [*pairs, rate_line("Clean first builds by highest need", rows, highest_need),
            rate_line("Clean first builds by routed name", rows, routed_name), "", *fable_lines(phases)]


def passes(rows):
    return len(rows) >= MIN_AT_LEVEL and sum(r["clean"] for r in rows) >= CLEAN_SHARE * len(rows)


def observed_level(group, need):
    return max((lv for lv in (0, 1, 2) if passes([r for r in group if r["load"]["needs"][need] == lv])), default=-1)


def observed(rows, table):
    """{'<model> <effort>': levels} of each candidate with MIN_BUILDS first builds routed to it."""
    keys = {c["name"]: f"{c['model']} {c['effort'].lower()}" for c in table["candidates"]}
    by_key = grouped([r for r in rows if r["name"] in keys], lambda r: keys[r["name"]])
    return {key: {**{need: observed_level(group, need) for need in OBSERVED_NEEDS}, "builds": len(group)}
            for key, group in by_key.items() if len(group) >= MIN_BUILDS}


def write_observed(path, rows, table):
    doc = {"checked": datetime.date.today().isoformat(), "min_builds": MIN_BUILDS, "candidates": observed(rows, table)}
    fable_week.save(path, doc)


def call_facts(folder):
    entries = events(os.path.join(folder, "stream.jsonl"))
    init = next((e for e in entries if e.get("type") == "system" and e.get("subtype") == "init"), {})
    costs = [e.get("total_cost_usd") or 0 for e in entries if e.get("type") == "result"]
    return {"readings": [usage_gate.windows_of(e) for e in entries if e.get("type") == "rate_limit_event"],
            "cost": costs[-1] if costs else 0, "fable": "fable" in str(init.get("model", "")).lower()}


def change(readings, window):
    """The window's first-to-last change in percent; None with one reading or a reset between."""
    seen = [r[window] for r in readings if window in r]
    return seen[-1][0] - seen[0][0] if len(seen) > 1 and seen[0][1] == seen[-1][1] else None


def ratio(pairs):
    """Summed change over summed dollars of (change, dollars) PAIRS; None when there is nothing to learn from."""
    usd = sum(u for _, u in pairs)
    rate = sum(d for d, _ in pairs) / usd if usd else None
    # a rate of 0 would leave fable_week dividing by it
    return rate if rate and rate > 0 else None


def run_week(run, weight):
    """(seven_day change, charged dollars) of one run's calls, a Fable call's cost times WEIGHT."""
    return (change(sum((c["readings"] for c in run), []), "seven_day"),
            sum(c["cost"] * (weight if c["fable"] else 1) for c in run))


def rates_learned(runs, current):
    """(percent_per_usd, fable_weight) from RUNS, each a list of call facts; a rate with nothing to learn from keeps
    its CURRENT value."""
    weight = current["fable_weight"]
    week = [run_week(run, weight) for run in runs]
    calls = [(c["fable"], change(c["readings"], "five_hour"), c["cost"]) for run in runs for c in run]
    fable = [(d, usd) for f, d, usd in calls if f and d is not None]
    other = [(d, usd) for f, d, usd in calls if not f and d is not None]
    per_usd = ratio([(d, usd) for d, usd in week if d is not None])
    fable_rate, other_rate = ratio(fable), ratio(other)
    return (current["percent_per_usd"] if per_usd is None else per_usd,
            weight if fable_rate is None or other_rate is None else fable_rate / other_rate)


def relearn(plan_dirs):
    """Relearns the Fable week's rates from the call folders of every run of PLAN_DIRS and saves them."""
    path = route_call.fable_path()
    runs = []
    for run in sum(map(plan_runs, plan_dirs), []):
        runs.append([call_facts(p) for _, _, p in numbered(run)])
    fable_week.set_rates(path, *rates_learned(runs, fable_week.load(path)["rates"]))
