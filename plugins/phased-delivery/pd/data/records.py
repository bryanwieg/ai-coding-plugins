"""Stage and phase records: attempts, runs, halts, findings and pinned revisions; the brief hash and stage status.

Each function returns a new document and leaves the one given unchanged; the caller saves it.
"""

import hashlib
import json


def add_attempt(stage: dict, attempt: dict) -> dict:
    """The stage with attempt appended under its brief's revision; n counts the tries of the same kind (fix or
    build) since the last commit, and an error is n 0, as build-check numbers them."""
    old = stage["record"].get("attempts", [])
    same = [x for x in old if x["fix"] == attempt["fix"] and x["result"] != "error" and not x["commit"]]
    n = 0 if attempt["result"] == "error" else len(same) + 1
    rest = {k: v for k, v in attempt.items() if k not in ("revision", "n")}
    return _with_record(stage, attempts=[*old, {"revision": stage["brief"]["revision"], "n": n, **rest}])


def add_run(phase: dict, run: dict) -> dict:
    """The phase with a review, prepare or revise run appended to its runs."""
    return _with_record(phase, runs=[*phase["record"].get("runs", []), run])


def pin_revision(stage: dict) -> dict:
    """The stage with its brief's hash stored under its revision, unless one is stored already."""
    revs, rev = stage["record"].get("revisions", {}), str(stage["brief"]["revision"])
    return stage if rev in revs else _with_record(stage, revisions={**revs, rev: brief_hash(stage["brief"])})


def set_halt(phase: dict, halt: dict | None, now: str) -> dict:
    """The phase with halt raised at now, or with None cleared, closing the open entry of its halts history."""
    old = phase["record"].get("halts", [])
    if halt:
        halts = [*old, {**{k: halt[k] for k in ("step", "stage", "reason", "detail")}, "raised": now, "cleared": None}]
    else:
        halts = [*old[:-1], {**old[-1], "cleared": old[-1]["cleared"] or now}] if old else []
    return _with_record(phase, halt=halt, **({"halts": halts} if halts else {}))


def set_findings(phase: dict, entries: list[dict]) -> dict:
    """The phase with entries as its review findings record."""
    return {**phase, "record": {**phase["record"], "findings": entries}}


def brief_hash(brief: dict) -> str:
    return hashlib.sha256(json.dumps(brief, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def pinned_start(record: dict, stages) -> str | None:
    """The phase record's start_commit once a stage of stages has an attempt; None before, so a phase that halted
    before building anything starts again from HEAD, with the plugin as of HEAD."""
    return record.get("start_commit") if any(s["record"].get("attempts") for s in stages) else None


def stage_status(stage: dict) -> str:
    """planned, in progress, done, or reopened when the brief's revision is above the committed build's."""
    rec = stage["record"]
    attempts = rec.get("attempts", [])
    if not rec.get("commit"):
        return "in progress" if attempts else "planned"
    built = max((a["revision"] for a in attempts if a["commit"] == rec["commit"]), default=stage["brief"]["revision"])
    return "reopened" if stage["brief"]["revision"] > built else "done"


def _with_record(doc, **fields):
    return {**doc, "record": {**doc["record"], **fields}}
