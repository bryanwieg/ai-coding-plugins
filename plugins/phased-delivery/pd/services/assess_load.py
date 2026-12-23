"""The fact sheet's Load and routing facts, and the Fable week's rates relearned from the plans' call folders."""

import glob
import itertools
import os
import re

from pd.data.files import json_object
from pd.data.plan import RecordedPhase
from pd.effects.stream_reads import completed_uses, tool_reads
from pd.effects.system import Git, Runner
from pd.effects.usage import windows_of
from pd.rules.assess import clean, first_build, headings_read, load_body, rates_learned
from pd.rules.load import needs
from pd.rules.routing import START_RATES, new_week, percent_per_usd
from pd.services.load import by_driver, dimensions
from pd.services.models import fable_path, load_week, read_week, save_week

FIRST_TURN = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def load_lines(plan_dir: str, phases: list[RecordedPhase], repo: str) -> list[str]:
    """The Load and routing body: each stage's first build with its load, clean rates and Fable's weekly percent;
    none when no stage has a first build."""
    git = Git(repo, Runner())
    rows = list(itertools.chain.from_iterable(_phase_rows(plan_dir, ph, git) for ph in phases))
    if not rows:
        return []
    return load_body(rows, phases, percent_per_usd(load_week(fable_path(), None)))


def _phase_rows(plan_dir, ph, git):
    runs = os.path.join(plan_dir, "runs", ph.dir)
    base = ph.rec.get("start_commit")
    built = [(sid, s) for sid, s in ph.stages.items() if first_build(s)]
    return [{**_stage_row(sid, s, _first_folder(runs, sid)), "load": _stage_load(s, git, base)} for sid, s in built]


def _stage_row(sid, s, folder):
    """One stage's first build, its call in folder."""
    first = first_build(s)
    size = _inputs_size(folder)
    return {"stage": sid, "name": (first.get("routed") or {}).get("name"),
            "pair": f"{first['model']} {first['effort']}", "clean": clean(s), "first_turn": _first_turn(folder),
            "inputs": size, "context_read": None if size is None else _context_read(folder)}


def _stage_load(s, git, base):
    """The load the stage's first build was routed on; for records from before routing the brief's load at base, or
    None when the repository lacks base or the brief cannot be measured (old-schema briefs)."""
    routed = first_build(s).get("routed")
    if routed or not base or git.runner.run(["git", "-C", git.top, "rev-parse", "--verify", "-q",
                                             f"{base}^{{commit}}"], git.top).code:
        return routed
    try:
        dims = dimensions(s["brief"], git, base, by_driver(s))
    except (KeyError, ValueError):
        return None
    return {"dims": dims, "needs": needs(dims)}


def _subfolders(folder):
    """The folders in folder, by name: a plan's runs/<phase dir>/ or a phase's run folders <stamp>/, earliest
    first."""
    return sorted(p for p in glob.glob(os.path.join(folder, "*")) if os.path.isdir(p))


def _numbered(run):
    """(number, label, folder) of a run folder's call folders, in number order."""
    found = [(re.fullmatch(r"(\d+)-(.+)", os.path.basename(p)), p) for p in glob.glob(os.path.join(run, "*"))]
    return sorted((int(m[1]), m[2], p) for m, p in found if m)


def _first_folder(runs, sid):
    """The stage's earliest build call folder under the phase's runs folder, or None."""
    called = itertools.chain.from_iterable(map(_numbered, _subfolders(runs)))
    return next((p for _, label, p in called if label == f"build-{sid}"), None)


def _events(path):
    """The JSON objects of a stream.jsonl's lines; none when it cannot be read."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []
    return [e for e in map(json_object, lines) if e is not None]


def _first_turn(folder):
    """Input, cache creation and cache read tokens of the first answer of the call in folder, or None."""
    entries = _events(os.path.join(folder, "stream.jsonl")) if folder else []
    usage = next((e["message"]["usage"] for e in entries
                  if e.get("type") == "assistant" and (e.get("message") or {}).get("usage")), None)
    return None if usage is None else sum(usage.get(k) or 0 for k in FIRST_TURN)


def _inputs_size(folder):
    """The prompt's characters from folder's inputs.json `sizes.prompt`; None without a usable inputs.json, as for a
    run from before it, whose inputs.md is ignored."""
    path = os.path.join(folder, "inputs.json") if folder else ""
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        sizes = (json_object(f.read()) or {}).get("sizes")
    prompt = sizes.get("prompt") if isinstance(sizes, dict) else None
    return prompt if type(prompt) is int else None


def _context_read(folder):
    """The headings of folder's context.md whose lines its call read; none without context.md."""
    path = os.path.join(folder, "context.md")
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        text = f.read()
    stream = os.path.join(folder, "stream.jsonl")
    uses = completed_uses(stream) if os.path.isfile(stream) else []
    found = itertools.chain.from_iterable(tool_reads(folder, b)[0] for b in uses)
    return headings_read(text, [(x, y) for p, x, y in found if p == "context.md"])


def relearn_rates(plan_dirs: list[str]) -> None:
    """Relearns the Fable week's percent_per_usd and fable_weight from the call folders of plan_dirs' runs into
    fable-week.json, keeping the record's week, use and calls."""
    path = fable_path()
    runs = [_run_facts(run) for run in itertools.chain.from_iterable(map(_plan_runs, plan_dirs))]
    rates = rates_learned(runs, load_week(path, None)["rates"])
    save_week(path, {**(read_week(path) or new_week(None, START_RATES)), "rates": rates})


def _plan_runs(plan_dir):
    return list(itertools.chain.from_iterable(map(_subfolders, _subfolders(os.path.join(plan_dir, "runs")))))


def _run_facts(run):
    return [_call_facts(p) for _, _, p in _numbered(run)]


def _call_facts(folder):
    entries = _events(os.path.join(folder, "stream.jsonl"))
    init = next((e for e in entries if e.get("type") == "system" and e.get("subtype") == "init"), {})
    costs = [e.get("total_cost_usd") or 0 for e in entries if e.get("type") == "result"]
    return {"readings": [windows_of(e) for e in entries if e.get("type") == "rate_limit_event"],
            "cost": costs[-1] if costs else 0, "fable": "fable" in str(init.get("model", "")).lower()}
