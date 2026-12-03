"""Render plan.md, each phase.md and a stage's section of its packet from the plan's JSON; plan-check.py calls it."""

import importlib.util
import itertools
import os

_plan_spec = importlib.util.spec_from_file_location("plan_check", os.path.join(os.path.dirname(__file__), "plan-check.py"))
plan_check = importlib.util.module_from_spec(_plan_spec)
_plan_spec.loader.exec_module(plan_check)
stage_status, phase_status = plan_check.stage_status, plan_check.phase_status
outcome_rows, registry, flatten = plan_check.outcome_rows, plan_check.registry, plan_check.flatten
load = plan_check.sibling("load")

def bullets(items, fmt):
    return [f"- {fmt(x)}" for x in items] or ["none"]


def decision_line(x):
    return f"{x['id']}: {x['text']} Reason: {x['reason']}"


def check_lines(stages, commands):
    """`- <cmd>: <seconds> s` of each command's last check recorded in the stages, or `- <cmd>: not yet run`."""
    seen = {}
    for s in stages.values():
        for a in s["record"].get("attempts", []):
            seen.update((c["cmd"], c["seconds"]) for c in a.get("checks", []))
    return bullets(commands, lambda c: f"{c}: {seen[c]} s" if c in seen else f"{c}: not yet run")


def contract_lines(sid, brief, contracts, existing):
    mine = [f"- {c['kind']} `{c['name']}` (provides; {', '.join(c['users'] + c['used_by'])}): {c['shape']}"
            for c in contracts if c["provided_by"] == sid]
    sources = {**{e["name"]: {**e, "provided_by": f"existing, `{e['path']}`"} for e in existing},
               **{c["name"]: c for c in contracts}}
    used = [f"- {c['kind']} `{c['name']}` (uses; {c['provided_by']}): {c['shape']}"
            for c in (sources[n] for n in brief["uses"] if n in sources)]
    return mine + used or ["none"]


def with_loads(repo, phases, nums):
    """The phases, each stage of those in NUMS with its load dimensions at the phase's base in REPO."""
    bases, loaded = plan_check.phase_bases(repo, phases), []
    for ph, pj, found in phases:
        base = bases[ph["phase"]] or "HEAD"
        loaded.append((ph, pj, {sid: {**s, "dims": load.dimensions(s["brief"], repo, base)} for sid, s in found.items()}
                       if ph["phase"] in nums else found))
    return loaded


def needs_cell(s):
    return load.needs_arg(load.needs(s["dims"]))


def load_line(s):
    d = s["dims"]
    return (f"Load: reasoning {d['reasoning']}, span {d['span']}, context lines {d['context_lines']}, "
            f"thinking {d['thinking']}, change lines {d['change_lines']}; needs {needs_cell(s)}")


def phase_rows(found, stages):
    return [t for t in outcome_rows(stages) if t["written_in"] in found or t["passes_from"] in found]


def render_stage(sid, s, plan, stages, proves):
    # the stage's section of phase.md, also the body of its packet
    b = s["brief"]
    c = b["context"]
    L = ["", f"## {sid} {b['title']}".rstrip(), "", f"Goal: {b['goal']}", f"Kind: {b.get('kind', '-')}", "", "Context:"]
    ctx = [f"- Builds on {x['source']}: {x['what']}" for x in c["builds_on"]]
    ctx += [f"- `{x['where']}`: {x['fact']}" for x in c["code_read"]]
    ctx += [f"- {x['doc'].capitalize()}, {x['section']}: \"{x['quote']}\"" for x in c["design"]]
    L += ctx or ["none"]
    L += ["", "Contracts:"] + contract_lines(sid, b, registry(stages), plan["existing"])
    L += ["", "Files:"] + bullets(b["files"], lambda x: f"`{x['path']}` ({x['action']}"
                                     + (f", {x['lines']}" if "lines" in x else "") + f"): {x['role']}")
    L += ["", "Behaviour:"] + bullets(b["behaviour"], lambda x:
          f"Given {x['given']}, when {x['when']}, then {x['then'].rstrip('.')}.")
    L += ["", "External inputs:"] + bullets(b["external_inputs"], lambda x:
          f"{x['source']}: {x['check']}; on failure, {x['on_failure']}")
    L += ["", "Tests:"] + bullets(b["tests"], lambda x:
          f"{x['action']} `{x['test'].strip('`')}` ({x['kind']}): "
          + (proves.get(x["test"].strip("`"), x["proves"]) if x["kind"] == "outcome" else x["proves"])
          + (f" (unit because: {x['why_unit']})" if x.get("why_unit") else ""))
    L += ["", "Done when:"] + bullets(b["done_when"], str)
    L += ["", "Checks:"] + bullets(b["checks"], lambda x: f"`{x}`")
    L += ["", "Out of scope:"] + bullets(b["out_of_scope"], str)
    L += ["", load_line(s)]
    return L


def render_phase(ph, pj, found, plan, stages):
    num, d = ph["phase"], pj["brief"]
    outcomes = {x["id"]: x["observable"] for x in plan["outcomes"]}
    rows = phase_rows(found, stages)
    proves = {t["test"]: outcomes.get(t["outcome"], t["outcome"]) for t in rows}
    L = [f"# Phase {num}: {ph['name']}", "",
         "Implement with the implement-in-phases skill; do not build from this file",
         "without it. Each stage's needs map to models in [models.md](../models.md).",
         f"Status: {phase_status(pj['record'], found)}", f"Before: {d['before']}", f"After: {d['after']}", "",
         f"Role: {d['role']}", f"Why: {d['why']}", f"How: {d['how']}", "", "## Assumptions"]
    L += bullets(d["assumptions"], lambda a: f"{a['status'].capitalize()}: {a['text']} ({a['evidence']})")
    if plan["size"]["verdict"] == "quick":
        L += ["", "## Size", "", "Quick plan:"] + bullets(plan["size"]["evidence"], str)
    L += ["", "## Outcome tests", f"Budget: {d['test_budget']}", "",
          "| Outcome | Test | Written in | Passes from |", "| --- | --- | --- | --- |"]
    L += [f"| {proves[t['test']]} | `{t['test']}` | {t['written_in']} | {t['passes_from']} |" for t in rows]
    L += ["", "## Stages", "", "| Stage | Goal | Needs | Order | Status | Kind |", "| --- | --- | --- | --- | --- | --- |"]
    L += [f"| {sid} | {s['brief']['goal']} | {needs_cell(s)} | {s['brief']['order']} | "
          f"{stage_status(s)} | {s['brief'].get('kind', '-')} |" for sid, s in found.items()]
    for sid, s in found.items():
        L += render_stage(sid, s, plan, stages, proves)
    notes = list(d["notes"])
    for x in plan["decisions"]:
        if "all" in x["phases"] or num in x["phases"]:
            line = f"{x['text']} Reason: {x['reason']}"
            if x.get("departs_from"):
                src = x["departs_from"]
                tag = "Assumed (user unavailable)" if x.get("user_answer") == "assumed" else "User's answer"
                line = f"{tag}, departs from the {src['doc']} ({src['section']}: \"{src['quote']}\"): {line}"
            notes.append(line)
    L += ["", "## Notes"] + bullets(notes, str)
    return "\n".join(L) + "\n"


def render_overview(plan, phases, stages):
    L = [f"# Plan: {plan['description']}", "",
         "Rendered by plan-check.py from plan.json and the stage files; never edited by hand.", "",
         f"Goal: {plan['goal']}", f"Why: {plan['why']}", "", "## Outcomes"]
    L += bullets(plan["outcomes"], lambda x: f"{x['id']} {x['title']}: {x['observable']} Check: {x['how_to_check']}")
    L += ["", "## Decisions"] + bullets(plan["decisions"], lambda x:
          f"{x['id']} (phases {', '.join(x['phases'])}): {x['text']} Reason: {x['reason']}")
    L += ["", "## Contracts"] + bullets(registry(stages), lambda c:
          f"{c['kind']} `{c['name']}` (provided by {c['provided_by']}; used by "
          f"{', '.join(c['users'] + c['used_by']) or 'none'}): {c['shape']}")
    L += ["", "## Existing interfaces"] + bullets(plan["existing"], lambda e:
          f"{e['kind']} `{e['name']}` (`{e['path']}`; used by "
          f"{', '.join(u for u, s in stages.items() if e['name'] in s['brief']['uses']) or 'none'}): {e['shape']}")
    L += ["", "## Phases", "", "| Phase | Kind | Status |", "| --- | --- | --- |"]
    L += [f"| [{ph['phase']} {ph['name']}]({ph['dir']}/phase.md) | {ph['kind']} | "
          f"{phase_status((pj or {}).get('record', {}), found)} |" for ph, pj, found in phases]
    # a pair is independent with no depends_on path either way and no file in common
    reach = {}
    for ph, _, _ in phases:
        reach[ph["phase"]] = set(ph["depends_on"]).union(*(reach[d] for d in ph["depends_on"]))
    files = {ph["phase"]: {f["path"] for f in itertools.chain.from_iterable(s["brief"]["files"] for s in found.values())}
             for ph, _, found in phases}
    nums = [ph["phase"] for ph, _, _ in phases]
    L += ["", "## Independent phases"] + bullets(
        [f"{a} and {b}" for a, b in itertools.combinations(nums, 2)
         if a not in reach[b] and not files[a] & files[b]], str)
    return "\n".join(L) + "\n"


def write(plan_dir, plan, phases, nums, repo):
    # writes phase.md for the phases in nums, then plan.md; returns the names written, relative to plan_dir
    stages = flatten(phases)
    texts = {f"{ph['dir']}/phase.md": render_phase(ph, pj, found, plan, stages)
             for ph, pj, found in with_loads(repo, phases, nums) if ph["phase"] in nums}
    texts["plan.md"] = render_overview(plan, phases, stages)
    for name, text in texts.items():
        with open(os.path.join(plan_dir, name), "w") as f:
            f.write(text)
    return list(texts)
