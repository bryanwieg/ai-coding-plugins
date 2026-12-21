"""The plan driver's layer sessions: whether a resume's transcript is in the run's config folder, a resumed call's
Changed input, the plan folder's entry hashes and the stamping of the runs a call appended."""

import glob
import os
from pathlib import Path

from pd.data.plan import stage_names
from pd.effects.sessions import last_ids
from pd.rules.plan_entries import changed_entries, changed_lines, entry_hashes
from pd.services.planner_call import EMPTY_PLANNING
from pd.services.run_phase import load_json, save_json

EMPTY_PLAN = {"phases": [], "decisions": [], "outcomes": []}  # the entries before plan.json exists


def resumable(plan_dir: str, config: str | None, a: dict) -> str | None:
    """D5: the absolute folder the resume of call args a continues, when its session.json id names a transcript in
    the config folder, found by a glob over projects/*; None otherwise, and the call starts a new session."""
    held = a.get("resume")
    ids = last_ids(plan_dir, [{"layer": a["layer"], "folder": held["after"]}]) if held and config else []
    found = ids and glob.glob(os.path.join(glob.escape(config), "projects", "*", f"{ids[0]}.jsonl"))
    return os.path.join(plan_dir, held["after"]) if found else None


def changed_input(plan_dir: str, docs: dict, a: dict) -> list[str]:
    """D4: the Changed lines of the resumed call of args a: its layer's entries and documents whose hashes differ
    from those the run of its resumed folder saw, every one when it saw none."""
    runs = [r for r in read_planning(plan_dir)["runs"] if r.get("folder") == a["resume"]["after"]]
    return changed_since(plan_dir, docs, a["phase"], (runs or [{}])[-1].get("seen"))


def changed_since(plan_dir: str, docs: dict, phase: str | None, seen: dict | None) -> list[str]:
    """The Changed lines for phase's layer of the entries and documents changed_keys gives for seen."""
    plan = read_json(plan_dir, "plan.json") or EMPTY_PLAN
    named = {k: v for k, v in docs.items() if v}
    return changed_lines(plan, _outlines(plan_dir, plan), phase, changed_keys(plan_dir, docs, seen), named)


def changed_keys(plan_dir: str, docs: dict, seen: dict | None) -> list[str]:
    """The entry and document keys whose hashes now differ from seen, a run's stamp; every one when it saw none."""
    return changed_entries(seen or {}, plan_hashes(plan_dir, docs))


def plan_hashes(plan_dir: str, docs: dict) -> dict:
    """entry_hashes of the plan folder as it is now and of the text of docs {spec/design: path or None}."""
    plan = read_json(plan_dir, "plan.json") or EMPTY_PLAN
    texts = {k: Path(v).read_text(encoding="utf-8") for k, v in docs.items() if v}
    return entry_hashes(plan, _outlines(plan_dir, plan), texts)


def stamp_runs(plan_dir: str, docs: dict, held: int, step_up: dict | None) -> None:
    """D4: planning.json's runs from index held on with seen, the plan folder's hashes now; a step-up try's runs but
    a stalled one also with the pick it left and the three failed tries' problems."""
    doc = read_planning(plan_dir)
    if len(doc["runs"]) <= held:
        return
    seen = plan_hashes(plan_dir, docs)
    up = {"stepped_from": step_up["from"], "failed": step_up["failed"]} if step_up else {}
    runs = [{**r, "seen": seen, **({} if r["result"] == "stalled" else up)} for r in doc["runs"][held:]]
    save_json(os.path.join(plan_dir, "planning.json"), {**doc, "runs": [*doc["runs"][:held], *runs]})


def phase_stages(plan_dir: str, plan: dict | None) -> dict:
    """{phase number: {stage id: stage file}} of each phase folder holding a phase.json."""
    found = {}
    for ph in plan["phases"] if plan else []:
        d = os.path.join(plan_dir, ph["dir"])
        if os.path.exists(os.path.join(d, "phase.json")):
            found[ph["phase"]] = {n[:-5]: read_json(d, n) for n in stage_names(d)}
    return found


def _outlines(plan_dir, plan):
    """{phase: {phase: phase.json, stages: {stage id: stage file}}} of each outlined phase."""
    dirs = {ph["phase"]: os.path.join(plan_dir, ph["dir"]) for ph in plan["phases"]}
    outlined = phase_stages(plan_dir, plan)
    return {n: {"phase": read_json(dirs[n], "phase.json"), "stages": s} for n, s in outlined.items()}


def read_planning(plan_dir: str) -> dict:
    """planning.json, empty before the first call."""
    return read_json(plan_dir, "planning.json") or EMPTY_PLANNING


def read_json(folder: str, name: str) -> dict | None:
    """The JSON file name in folder, None when it is not there yet."""
    path = os.path.join(folder, name)
    return load_json(path) if os.path.exists(path) else None
