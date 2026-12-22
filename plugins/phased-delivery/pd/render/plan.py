"""plan.md and phase.md of a plan."""

import itertools

from pd.data.plan import is_outline
from pd.render.inputs import bullets
from pd.rules.load import needs, needs_arg
from pd.rules.plan import brief_items, outcome_rows, phase_status, registry, stage_status
from pd.rules.pushback import pick_mix, pick_name


def check_lines(stages: dict, commands: list[str]) -> list[str]:
    """`- <cmd>: <seconds> s` of each command's last check recorded in the stages, or `- <cmd>: not yet run`."""
    attempts = itertools.chain.from_iterable(s["record"].get("attempts", []) for s in stages.values())
    checks = itertools.chain.from_iterable(a.get("checks", []) for a in attempts)
    seen = {c["cmd"]: c["seconds"] for c in checks}
    return bullets(commands, lambda c: f"{c}: {seen[c]} s" if c in seen else f"{c}: not yet run")


def _contract_lines(sid, plan, stages):
    brief, contracts = stages[sid]["brief"], registry(stages)
    mine = [f"- {c['kind']} `{c['name']}` (provides; {', '.join(c['users'] + c['used_by'])}): {c['shape']}"
            for c in contracts if c["provided_by"] == sid]
    existing = {e["name"]: {**e, "provided_by": f"existing, `{e['path']}`"} for e in plan["existing"]}
    sources = {**existing, **{c["name"]: c for c in contracts}}
    used = [f"- {c['kind']} `{c['name']}` (uses; {c['provided_by']}): {c['shape']}"
            for c in (sources[n] for n in brief["uses"] if n in sources)]
    return mine + used or ["none"]


def _needs_cell(s):
    return needs_arg(needs(s["dims"]))


def _load_line(s):
    d = s["dims"]
    return (f"Load: reasoning {d['reasoning']}, span {d['span']}, context lines {d['context_lines']}, "
            f"thinking {d['thinking']}, change lines {d['change_lines']}; needs {_needs_cell(s)}")


def _context_lines(c):
    ctx = ([f"- Builds on {x['source']}: {x['what']}" for x in c["builds_on"]]
           + [f"- `{x['where']}`: {x['fact']}" for x in c["code_read"]]
           + [f"- {x['doc'].capitalize()}, {x['section']}: \"{x['quote']}\"" for x in c["design"]])
    return ctx or ["none"]


def _file_line(x):
    lines = f", {x['lines']}" if "lines" in x else ""
    return f"`{x['path']}` ({x['action']}{lines}): {x['role']}"


def _test_line(x, proves):
    """proves is keyed by (outcome, test), and by test for an entry naming no outcome."""
    test = x["test"].strip("`")
    said = proves.get((x.get("outcome"), test), proves.get(test, x["proves"])) if x["kind"] == "outcome" else x["proves"]
    why = f" (unit because: {x['why_unit']})" if x.get("why_unit") else ""
    return f"{x['action']} `{x['test'].strip('`')}` ({x['kind']}): {said}{why}"


def render_stage(sid: str, s: dict, plan: dict, stages: dict, proves: dict) -> list[str]:
    """The lines of stage sid's section of phase.md, also the body of its packet; s carries dims, its load
    dimensions."""
    b = s["brief"]
    if is_outline(b):
        return _outline_lines(sid, s, _contract_lines(sid, plan, stages))
    head = ["", f"## {sid} {b['title']}".rstrip(), "", f"Goal: {b['goal']}", f"Kind: {b.get('kind', '-')}", "",
            "Context:"]
    return (head + _context_lines(b["context"])
            + ["", "Contracts:"] + _contract_lines(sid, plan, stages)
            + ["", "Files:"] + bullets(b["files"], _file_line)
            + ["", "Behaviour:"] + bullets(b["behaviour"], lambda x:
                                           f"Given {x['given']}, when {x['when']}, then {x['then'].rstrip('.')}.")
            + ["", "External inputs:"] + bullets(b["external_inputs"], lambda x:
                                                 f"{x['source']}: {x['check']}; on failure, {x['on_failure']}")
            + ["", "Tests:"] + bullets(b["tests"], lambda x: _test_line(x, proves))
            + ["", "Done when:"] + bullets(b["done_when"], str)
            + ["", "Checks:"] + bullets(b["checks"], lambda x: f"`{x}`")
            + ["", "Out of scope:"] + bullets(b["out_of_scope"], str)
            + ["", _load_line(s)])


def _pick_text(picks):
    return ", ".join(f"{tool} {pick_name(row)}" for tool, row in picks.items())


def _outline_lines(sid, s, contracts):
    """An outline stage's section: its outline, needs, build pick and the brief call's pick; prepare writes the rest of its
    brief."""
    b = s["brief"]
    build = [f"Pick: {_pick_text(s['picks'])}"] if "picks" in s else []
    brief = _pick_text(s.get("brief_picks", {})) or "written at prepare"
    return (["", f"## {sid} {b['title']}".rstrip(), "", f"Kind: {b.get('kind', '-')}", f"Order: {b['order']}",
             "", "Contracts:"] + contracts
            + ["", "Files:"] + bullets(b["files"], _file_line)
            + ["", _load_line(s)] + build + ["", f"Brief: {brief}"])


def _decision_note(x):
    # the id is shown so a stage brief may cite its phase's own decisions by it
    line = f"{x['text']} Reason: {x['reason']}"
    if not x.get("departs_from"):
        return f"{x['id']}: {line}"
    src = x["departs_from"]
    tag = "Assumed (user unavailable)" if x.get("user_answer") == "assumed" else "User's answer"
    return f"{x['id']}: {tag}, departs from the {src['doc']} ({src['section']}: \"{src['quote']}\"): {line}"


def _stage_row(sid, s, show_picks):
    b = s["brief"]
    pick = f" {_pick_text(s.get('picks', {}))} |" if show_picks else ""
    return (f"| {sid} | {b.get('goal', '-')} | {_needs_cell(s)} |{pick} {b['order']} | {stage_status(s)} | "
            f"{b.get('kind', '-')} |")


def _stage_table(found):
    """The Stages section: the stage table, with a Pick column and the phase's picks line when the stages have picks."""
    mix = pick_mix(found)
    cols = ["Stage", "Goal", "Needs"] + (["Pick"] if mix else []) + ["Order", "Status", "Kind"]
    table = ["", "## Stages", "", f"| {' | '.join(cols)} |", "| --- " * len(cols) + "|"]
    return table + [_stage_row(sid, s, bool(mix)) for sid, s in found.items()] + _picks_line(mix)


def _picks_line(mix):
    """The pick mix line, none when no stage has a pick."""
    entries = []
    for tool, picks in mix.items():
        counts = ", ".join(f"{name}: {pick['stages']}" for name, pick in picks.items())
        cost = sum(pick["cost"] for pick in picks.values())
        entries.append(f"{tool}: {counts} (estimated build cost: {cost:g})")
    return ["", "Picks: " + "; ".join(entries)] if entries else []


def render_phase(ph: dict, pj: dict, found: dict, plan: dict, stages: dict) -> str:
    """phase.md of the phase."""
    num, d = ph["phase"], pj["brief"]
    outcomes = {x["id"]: x["observable"] for x in plan["outcomes"]}
    rows = [t for t in outcome_rows(stages) if t["written_in"] in found or t["passes_from"] in found]
    # several outcomes may share one test (a parametrized table): each row keeps its own outcome's text
    said = [((t["outcome"], t["test"]), outcomes.get(t["outcome"], t["outcome"])) for t in rows]
    proves = {**{test: text for (_, test), text in said}, **dict(said)}
    head = [f"# Phase {num}: {ph['name']}", "",
            "Implement with the implement-in-phases skill; do not build from this file",
            "without it. Each stage's needs map to models in [models.md](../models.md).",
            f"Status: {phase_status(pj['record'], found)}", f"Before: {d['before']}", f"After: {d['after']}", "",
            f"Role: {d['role']}", f"Why: {d['why']}", f"How: {d['how']}", "", "## Assumptions"]
    assumed = bullets(d["assumptions"], lambda a: f"{a['status'].capitalize()}: {a['text']} ({a['evidence']})")
    quick = plan["size"]["verdict"] == "quick"
    sized = ["", "## Size", "", "Quick plan:"] + bullets(plan["size"]["evidence"], str) if quick else []
    tests = ["", "## Outcome tests", f"Budget: {d['test_budget']}", "",
             "| Outcome | Test | Written in | Passes from |", "| --- | --- | --- | --- |"]
    tests += [f"| {proves[t['outcome'], t['test']]} | `{t['test']}` | {t['written_in']} | {t['passes_from']} |" for t in rows]
    table = _stage_table(found)
    sections = itertools.chain.from_iterable(render_stage(sid, s, plan, stages, proves) for sid, s in found.items())
    notes = list(d["notes"]) + [_decision_note(x) for x in plan["decisions"]
                                if "all" in x["phases"] or num in x["phases"]]
    lines = head + assumed + sized + tests + table + list(sections) + ["", "## Notes"] + bullets(notes, str)
    return "\n".join(lines) + "\n"


def _independent(phases):
    """'a and b' for each pair of phases with no depends_on path either way and no file in common."""
    reach = {}
    for ph, _, _ in phases:
        reach[ph["phase"]] = set(ph["depends_on"]).union(*(reach[d] for d in ph["depends_on"]))
    files = {ph["phase"]: _paths(found) for ph, _, found in phases}
    nums = [ph["phase"] for ph, _, _ in phases]
    return [f"{a} and {b}" for a, b in itertools.combinations(nums, 2) if a not in reach[b] and not files[a] & files[b]]


def _paths(found):
    return {f["path"] for _, f in brief_items(found, "files")}


def _contract_line(c):
    return (f"{c['kind']} `{c['name']}` (provided by {c['provided_by']}; used by "
            f"{', '.join(c['users'] + c['used_by']) or 'none'}): {c['shape']}")


def _existing_line(e, stages):
    users = ", ".join(u for u, s in stages.items() if e["name"] in s["brief"]["uses"])
    return f"{e['kind']} `{e['name']}` (`{e['path']}`; used by {users or 'none'}): {e['shape']}"


def render_overview(plan: dict, phases: list, stages: dict) -> str:
    """plan.md."""
    head = [f"# Plan: {plan['description']}", "",
            "Rendered by plan-check.py from plan.json and the stage files; never edited by hand.", "",
            f"Goal: {plan['goal']}", f"Why: {plan['why']}", "", "## Outcomes"]
    rows = [f"| [{ph['phase']} {ph['name']}]({ph['dir']}/phase.md) | {ph['kind']} | "
            f"{phase_status((pj or {}).get('record', {}), found)} |" for ph, pj, found in phases]
    lines = (head + bullets(plan["outcomes"], lambda x:
                            f"{x['id']} {x['title']}: {x['observable']} Check: {x['how_to_check']}")
             + ["", "## Decisions"] + bullets(plan["decisions"], lambda x:
                                              f"{x['id']} (phases {', '.join(x['phases'])}): {x['text']} "
                                              f"Reason: {x['reason']}")
             + ["", "## Contracts"] + bullets(registry(stages), _contract_line)
             + ["", "## Existing interfaces"] + bullets(plan["existing"], lambda e: _existing_line(e, stages))
             + ["", "## Phases", "", "| Phase | Kind | Status |", "| --- | --- | --- |"] + rows
             + _picks_line(pick_mix(stages))
             + ["", "## Independent phases"] + bullets(_independent(phases), str))
    return "\n".join(lines) + "\n"
