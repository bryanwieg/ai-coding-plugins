"""The stage packet, the only plan text a builder is given, and the relocation of moved citations."""

import itertools
import os

from pd.data.files import load_json, save_json
from pd.data.plan import is_outline, read_plan_files, stage_names
from pd.render.inputs import decision_line
from pd.render.plan import bullets, check_lines, render_stage
from pd.rules.citations import WHERE, norm
from pd.rules.plan import flatten, outcome_rows
from pd.services.plan_check import Git, Runner, with_loads
from pd.services.sources import relocated


def packet(plan_dir: str, sid: str, repo: str | None = None) -> str | None:
    """The stage packet of sid (a docs stage's holds every outcome); None when sid is not a stage."""
    plan, phases = read_plan_files(plan_dir)
    git = Git(repo or Git(plan_dir, Runner()).toplevel() or plan_dir, Runner())
    found = next(((pj, f[sid]) for _, pj, f in with_loads(git, phases, [sid[:2]]) if sid in f), None)
    if found is None:
        return None
    pj, s = found
    stages = flatten(phases)
    named, proves = _proves(plan, s, stages)
    docs = s["brief"].get("kind") == "docs"
    shown = [x for x in plan["outcomes"] if docs or x["id"] in named]
    return "\n".join(_head(plan, pj["brief"], shown) + render_stage(sid, s, plan, stages, proves)
                     + ["", "Check times:"] + check_lines(stages, s["brief"]["checks"])) + "\n"


def _proves(plan, s, stages):
    """The stage's outcome tests' outcome ids, and {(outcome, test): its observable with the test's own proves text},
    also keyed by test for an entry naming no outcome."""
    outcomes = {x["id"]: x["observable"] for x in plan["outcomes"]}
    written = {t["test"]: t["outcome"] for t in outcome_rows(stages)}  # a `turns on` entry names no outcome
    own = [(t.get("outcome") or written.get(test), test, t["proves"])
           for t, test in ((t, t["test"].strip("`")) for t in s["brief"]["tests"] if t["kind"] == "outcome")]
    own = [(o, test, said) for o, test, said in own if o and test in written]
    # only the packet adds the test's own proves text, so phase.md keeps the observable alone
    said = [((o, test), f"{outcomes.get(o, o)}; the test proves: {text}") for o, test, text in own]
    return {o for o, _, _ in own}, {**{test: text for (_, test), text in said}, **dict(said)}


def _head(plan, d, shown):
    """The phase brief's lines, the decisions, assumptions, notes and the shown outcomes."""
    head = [f"Role: {d['role']}", f"Why: {d['why']}", f"How: {d['how']}",
            f"Before: {d['before']}", f"After: {d['after']}", f"Test budget: {d['test_budget']}"]
    assumptions = bullets(d["assumptions"], lambda a: f"{a['status'].capitalize()}: {a['text']} ({a['evidence']})")
    outcomes = bullets(shown, lambda x: f"{x['id']} {x['observable']} Check: {x['how_to_check']}")
    return (head + ["", "Decisions:"] + bullets(plan["decisions"], decision_line) + ["", "Assumptions:"]
            + assumptions + ["", "Notes:"] + bullets(d["notes"], str) + ["", "Outcomes:"] + outcomes)


def relocate(plan_dir: str, phase: str, repo: str, base: str | None) -> tuple[int, list[str], list[str]]:
    """Rewrites the moved code_read citations of phase's stages with no attempt; exit, stdout and stderr lines."""
    plan = load_json(os.path.join(plan_dir, "plan.json"))
    pdir = next((os.path.join(plan_dir, ph["dir"]) for ph in plan["phases"] if ph["phase"] == phase), None)
    if base is None or pdir is None:
        return 2, [], ["--relocate needs --base COMMIT" if pdir else f"--relocate {phase} is not a phase of the plan"]
    git = Git(repo, Runner())
    moved = (_relocate_stage(git, base, os.path.join(pdir, name)) for name in stage_names(pdir))
    return 0, list(itertools.chain.from_iterable(moved)), []


def _relocate_stage(git, base, path):
    """Rewrites the stage file's moved citations unless it is an outline or has an attempt or a pinned revision; a
    line per change."""
    s = load_json(path)
    # a pinned revision is checked against its hash at start, so rewriting it would halt brief-changed
    # an outline has no citations yet
    if is_outline(s["brief"]) or s["record"].get("attempts") or \
            str(s["brief"]["revision"]) in s["record"].get("revisions", {}):
        return []
    paths, cites = [f["path"] for f in s["brief"]["files"]], s["brief"]["context"]["code_read"]

    def moved(x):
        m = WHERE.fullmatch(x["where"].strip().strip("`"))
        return _moved_where(m, x["shows"], m and relocated(git, base, x["where"], x["shows"], paths))

    new = [{**x, "where": moved(x) or x["where"]} for x in cites]
    if new != cites:
        save_json(path, {**s, "brief": {**s["brief"], "context": {**s["brief"]["context"], "code_read": new}}})
    return [f"{os.path.basename(path)[:-5]}: {old['where']} -> {now['where']}" for old, now in zip(cites, new)
            if old != now]


def _moved_where(m, shows, found):
    """The citation m's where as found now when its shows words left its lines; None when they did not or are not found now."""
    if not found or found[4]:
        return None
    cited = found[3][int(m.group(2)) - 1:int(m.group(3) or m.group(2))]
    stays = found[0] == m.group(1) and norm(shows) in norm(" ".join(cited))
    return None if stays else f"{found[0]}:{found[1]}-{found[2]}"
