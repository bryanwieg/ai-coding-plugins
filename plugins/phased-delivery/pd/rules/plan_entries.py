"""The plan's entries as a planning session saw them: their hashes, the ones changed since, their Changed input
lines, and the layer session a re-entry continues.

Pure: no file, process or clock access.
"""

import hashlib
import json

from pd.rules.stamps import seconds_of

NOTE = "Review round 1, at build: "  # the driver's own notes in phase.json's brief
WITHIN = 3000  # D5: seconds a layer session stays resumable after its run ended


def plan_slice(plan: dict, phase: str) -> dict:
    """The plan cut to phase: goal, why, the phase's entry, its decisions and outcomes, existing, and the other
    phases' name, kind, depends_on and provides."""
    return {"goal": plan["goal"], "why": plan["why"], "phase": next(p for p in plan["phases"] if p["phase"] == phase),
            "decisions": [d for d in plan["decisions"] if _in_slice(d, phase)],
            "outcomes": [o for o in plan["outcomes"] if o["phase"] == phase], "existing": plan["existing"],
            "other_phases": [_other(p) for p in plan["phases"] if p["phase"] != phase]}


def _other(p):
    return {"phase": p["phase"], "name": p["name"], "kind": p["kind"], "depends_on": p["depends_on"],
            "provides": p.get("provides", [])}


def _in_slice(decision, phase):
    return bool({phase, "all"} & set(decision["phases"]))


def _digest(value) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def _own_brief(brief: dict) -> dict:
    """The phase brief without the driver's review notes; no `notes` when none are the author's."""
    kept = [n for n in brief.get("notes", []) if not n.startswith(NOTE)]
    rest = {k: v for k, v in brief.items() if k != "notes"}
    return {**rest, "notes": kept} if kept else rest


def _entries(plan: dict, outlines: dict) -> dict:
    found = {f"phase {p['phase']}": p for p in plan["phases"]}
    found.update({d["id"]: d for d in plan["decisions"]})
    found.update({o["id"]: o for o in plan["outcomes"]})
    for number, outline in outlines.items():
        found[f"outline {number}"] = _own_brief(outline["phase"]["brief"])
        found.update({sid: s["brief"] for sid, s in outline["stages"].items()})
    return found


def entry_hashes(plan: dict, outlines: dict[str, dict], docs: dict[str, str]) -> dict[str, str]:
    """sha256 of each entry's JSON or doc's text, keyed `phase NN`, `Dn`, `On`, `NN.n`, `outline NN`, `spec`,
    `design`."""
    return {**{k: _digest(v) for k, v in _entries(plan, outlines).items()}, **{k: _digest(t) for k, t in docs.items()}}


def changed_entries(seen: dict[str, str], now: dict[str, str]) -> list[str]:
    """The keys whose hash differs or that one side lacks, sorted."""
    return sorted(k for k in seen.keys() | now.keys() if seen.get(k) != now.get(k))


def _cut(key: str, entry, phase: str):
    """The slice's cut of key's entry, False when the key lies outside phase's slice; entry None is a removed one."""
    kind, _, number = key.partition(" ")
    if key.startswith("phase "):
        return entry if number == phase or entry is None else _other(entry)
    if kind == "outline":
        return entry if number == phase else False
    if "." in key:
        return entry if key.split(".")[0] == phase else False
    if entry is None:
        return None
    holds = _in_slice(entry, phase) if "phases" in entry else entry["phase"] == phase
    return entry if holds else False


def changed_lines(plan: dict, outlines: dict, phase: str | None, keys: list[str], docs: dict) -> list[str]:
    """The Changed input lines for keys, cut to phase's slice and outline; all of them for None."""
    entries = _entries(plan, outlines)
    bullets = []
    for key in sorted(k for k in keys if k not in docs):
        entry = entries.get(key)
        if phase is None:
            cut = False if key.startswith("outline ") or "." in key else entry
        else:
            cut = _cut(key, entry, phase)
        if cut is not False:
            bullets.append({"key": key, "entry": cut})
    bullets += [{"doc": k, "path": docs[k]} for k in sorted(keys) if k in docs]
    return ["- Changed:", *(f"  - {json.dumps(b)}" for b in bullets)] if bullets else ["- Changed:", "  none"]


def review_layer(phase: str | None) -> str:
    """The review layer whose now findings a revise for phase answers: the plan's or the phase's outline's."""
    return "architecture" if phase is None else "outline-review"


def last_run(runs: list[dict], layer: str, phase: str | None, accepted: bool) -> int:
    """The index of the last run of layer for phase that is no reviewer check, of an accepted one when accepted; -1
    when there is none."""
    found = [i for i, x in enumerate(runs) if (x["layer"], x.get("phase")) == (layer, phase)
             and x.get("step") != "check" and (x["result"] == "accepted" or not accepted)]
    return found[-1] if found else -1


def is_check(r: dict, review: str, phase: str | None) -> bool:
    """Whether run r is an accepted reviewer check of the review layer for phase."""
    return (r["layer"], r.get("phase"), r["result"], r.get("step")) == (review, phase, "accepted", "check")


def layer_session(planning: dict, layer: str, phase: str | None, now: float) -> dict | None:
    """The last run of layer for phase that left a session, when its `ended` is under 3000 s before now."""
    found = [r for r in planning["runs"] if (r["layer"], r.get("phase")) == (layer, phase) and r.get("session")
             and r.get("folder") and r.get("ended") and r["result"] != "stalled"]
    if not found:
        return None
    ended = seconds_of(found[-1]["ended"])
    return found[-1] if now - ended < WITHIN else None
