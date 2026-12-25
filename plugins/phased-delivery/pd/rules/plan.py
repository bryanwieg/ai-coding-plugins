"""The structure of a plan: its stages in order, their positions, contracts, outcome tests and status."""
import itertools
import re

from pd.data.records import stage_status
from pd.rules.driver import build_order
from pd.data.plan import is_test
from pd.rules.load import MIDPOINTS, band

_PARALLEL = re.compile(r"parallel with (\d\d\.\d+)")


def flatten(phases: list[tuple[dict, dict | None, dict]]) -> dict:
    """Stage id -> stage file with phase and file added, in plan order."""
    flat = {}
    for ph, _, found in phases:
        flat |= {sid: {**s, "phase": ph["phase"], "file": f"{ph['dir']}/{sid}.json"} for sid, s in found.items()}
    return flat


def is_curator_phase(ph: dict, stages: dict) -> bool:
    """True for a plan.json phase of kind docs with no stage file."""
    return ph["kind"] == "docs" and not stages


def with_docs_phase(plan: dict, staged_docs: dict | None = None) -> dict:
    """Keep legacy staged docs when a revision omits it, or supply the driver's fixed phase."""
    work = _work_phase_ids(plan)
    phases = plan["phases"]
    if len(work) == len(phases):
        num = f"{len(phases) + 1:02d}"
        phases = [*phases, staged_docs or {"phase": num, "dir": f"{num}-docs", "name": "Docs", "kind": "docs"}]
    return {**plan, "phases": [{**ph, "depends_on": work} if ph["kind"] == "docs" else ph for ph in phases]}


def _work_phase_ids(plan: dict) -> list[str]:
    return [ph["phase"] for ph in plan["phases"] if ph["kind"] != "docs"]


def build_positions(stages: dict) -> dict[str, int]:
    """Each stage's build position from 1; a parallel stage shares its partner's position."""
    phases = dict.fromkeys(s.get("phase") for s in stages.values())
    ordered = itertools.chain.from_iterable(build_order(_of_phase(stages, ph)) for ph in phases)
    pos = {}
    for sid in ordered:
        partner = _PARALLEL.match(stages[sid]["brief"]["order"])
        shared = partner and pos.get(partner.group(1))
        pos[sid] = shared or len(set(pos.values())) + 1
    return pos


def unbuilt_stages(stages: dict, sid: str) -> list[tuple[str, list[tuple[str, str]], list[str]]]:
    """(stage, [(action, path) it writes], [contract of sid's uses it provides]) of each strictly earlier uncommitted
    stage, in build order."""
    pos, uses = build_positions(stages), stages[sid]["brief"].get("uses", [])
    earlier = [s for s in build_order(stages) if pos[s] < pos[sid] and not stages[s]["record"].get("commit")]
    return [(s, [(f["action"], f["path"]) for f in stages[s]["brief"]["files"]],
             [c["name"] for c in stages[s]["brief"].get("provides", []) if c["name"] in uses]) for s in earlier]


def _of_phase(stages, ph):
    return {sid: s for sid, s in stages.items() if s.get("phase") == ph}


def registry(stages: dict) -> list[dict]:
    """Each provided contract with provided_by and users."""
    return [{**c, "provided_by": sid, "users": _users(stages, c["name"])}
            for sid, c in brief_items(stages, "provides")]


def derived_depends(plan: dict, phase: str, outlined: dict[str, dict]) -> list[str]:
    """phase's depends_on from its stages' uses: the earlier phases providing a contract they use, in plan.json or an
    outlined stage, or every work phase for the docs phase; outlined is {phase: {stage id: stage file}}."""
    if next(ph for ph in plan["phases"] if ph["phase"] == phase)["kind"] == "docs":
        return _work_phase_ids(plan)
    provider = {}
    for ph in plan["phases"]:
        provider.update({c["name"]: ph["phase"] for c in ph.get("provides", [])})
    for n, found in outlined.items():
        provided = itertools.chain.from_iterable(s["brief"]["provides"] for s in found.values())
        provider.update({c["name"]: n for c in provided})
    own_stages = outlined.get(phase, {}).values()
    uses = itertools.chain.from_iterable(s["brief"]["uses"] for s in own_stages)
    return sorted({provider[u] for u in uses if provider.get(u, phase) < phase})


def brief_items(stages: dict, field: str):
    """(stage id, item) for each item of each stage brief's list field, in plan order."""
    for sid, s in stages.items():
        for item in s["brief"].get(field, []):
            yield sid, item


def _users(stages, name):
    return [sid for sid, s in stages.items() if name in s["brief"]["uses"]]


def outcome_rows(stages: dict) -> list[dict]:
    """Each outcome test: outcome, test, written_in, passes_from."""
    tests = [(sid, t) for sid, t in brief_items(stages, "tests") if t["kind"] == "outcome"]
    turned_on = {t["test"].strip("`"): sid for sid, t in tests if t["action"] == "turns on"}
    return [{"outcome": t["outcome"], "test": t["test"].strip("`"), "written_in": sid,
             "passes_from": turned_on.get(t["test"].strip("`"), sid)}
            for sid, t in tests if t["action"] == "writes" and "outcome" in t]


def phase_status(record: dict, stages: dict) -> str:
    """The status of the phase with record and stages."""
    if record.get("built"):
        return f"built {record['built']}"
    halt = record.get("halt")
    if halt:
        return f"halted: {halt['reason']}"
    states = {sid: stage_status(s) for sid, s in stages.items()}
    if all(x == "planned" for x in states.values()):
        return "planned"
    done = ", ".join(k for k, x in states.items() if x == "done")
    return f"in progress (stages done: {done or 'none'})"


def size(brief: dict) -> int:
    """A stage's estimated non-test lines: its files' line bucket midpoints."""
    return sum(MIDPOINTS[f["lines"]] for f in brief["files"] if not is_test(f["path"]))


def stage_lines(brief: dict) -> str:
    """The stage's lines bucket: its own, else the bucket of its non-test files' summed midpoints."""
    if "lines" in brief:
        return brief["lines"]
    return list(MIDPOINTS)[band(size(brief), 30, 151)]  # 151: a total of 150 is still 30-150
