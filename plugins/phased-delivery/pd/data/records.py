"""Each function that changes a stage or phase returns a new document; the caller saves it."""

import hashlib
import json


def add_attempt(stage: dict, attempt: dict) -> dict:
    """The stage with attempt appended under its brief's revision; n counts the tries of the same kind (fix or
    build) since the last commit, and an error is n 0."""
    old = stage["record"].get("attempts", [])
    same = [x for x in old if x["fix"] == attempt["fix"] and x["result"] != "error" and not x["commit"]]
    n = 0 if attempt["result"] == "error" else len(same) + 1
    rest = {k: v for k, v in attempt.items() if k not in ("revision", "n")}
    return _with_record(stage, attempts=[*old, {"revision": stage["brief"]["revision"], "n": n, **rest}])


def add_run(phase: dict, run: dict) -> dict:
    return _with_record(phase, runs=[*phase["record"].get("runs", []), run])


def pin_revision(stage: dict) -> dict:
    revs, rev = stage["record"].get("revisions", {}), str(stage["brief"]["revision"])
    return stage if rev in revs else _with_record(stage, revisions={**revs, rev: json_hash(stage["brief"])})


def set_halt(phase: dict, halt: dict | None, now: str) -> dict:
    """The phase with halt raised at now, or with None cleared, closing the open entry of its halts history."""
    old = phase["record"].get("halts", [])
    if halt:
        halts = [*old, {**{k: halt[k] for k in ("step", "stage", "reason", "detail")}, "raised": now, "cleared": None}]
    else:
        halts = [*old[:-1], {**old[-1], "cleared": old[-1]["cleared"] or now}] if old else []
    return _with_record(phase, halt=halt, **({"halts": halts} if halts else {}))


def set_findings(phase: dict, entries: list[dict]) -> dict:
    return {**phase, "record": {**phase["record"], "findings": entries}}


def settle_stage(stage: dict, rows: list[dict], brief: dict | None) -> dict:
    """A restored brief gets a revision above every pin so it can pass the gate again."""
    settled = _with_record(stage, stage_review_findings=rows)
    if brief is None:
        return settled
    revision = max([brief["revision"], *map(int, stage["record"].get("revisions", {}))]) + 1
    return {**settled, "brief": {**brief, "revision": revision}}


def json_hash(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def pinned_start(record: dict, stages) -> str | None:
    """The phase record's start_commit once a stage of stages has an attempt; None before, so a phase that halted
    before building anything starts again from HEAD, with the plugin as of HEAD."""
    return record.get("start_commit") if any(s["record"].get("attempts") for s in stages) else None


def by_driver(stage: dict) -> bool:
    return stage.get("record", {}).get("brief_by") == "driver"


def stage_status(stage: dict) -> str:
    """planned, in progress, done, or reopened when the brief's revision is above the committed build's."""
    rec = stage["record"]
    attempts = rec.get("attempts", [])
    if not rec.get("commit"):
        return "in progress" if attempts else "planned"
    built = max((a["revision"] for a in attempts if a["commit"] == rec["commit"]), default=stage["brief"]["revision"])
    return "reopened" if stage["brief"]["revision"] > built else "done"


def in_review_rebuild(record: dict, sid: str | None) -> bool:
    rebuild = record.get("review_rebuild", {})
    return sid in rebuild.get("briefs", {}) or sid in rebuild.get("added", [])


def rebuild_failure(record: dict, sid: str, stage: dict) -> str | None:
    """None to keep building, empty to resume recovery, or the failure to record before recovery."""
    attempts = stage["record"].get("attempts", [])
    if not attempts or not in_review_rebuild(record, sid):
        return None
    brief, last = stage["brief"], attempts[-1]
    if last["revision"] != brief["revision"]:
        return None
    kept = record["review_rebuild"]["briefs"].get(sid)
    if last.get("origin") == "recheck" and kept and brief == {**kept, "revision": brief["revision"]}:
        return ""
    if last["result"] in ("stopped", "blocked"):
        return last["why"] or last["result"]
    return None


def _with_record(doc, **fields):
    return {**doc, "record": {**doc["record"], **fields}}
