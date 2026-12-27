import itertools
import os

from pd.data.files import load_json, save_json
from pd.data.plan import STAGE_FILE
from pd.data.records import in_review_rebuild, set_findings, settle_stage, stage_status
from pd.rules import review
from pd.rules.driver import build_order
from pd.rules.stage_review import authored
from pd.services.calls import call, keep_handoff, record_charged
from pd.services.run_context import (Halt, claim, gated, phase_record, plan_check, plan_doc, plan_docs, read_stages,
                                     restore, say)

NAMES = {("conformance", 1): "review.json", ("structure", 1): "review-structure.json",
         ("conformance", 2): "review-r2.json", ("structure", 2): "review-structure-r2.json",
         ("tests", 1): "review-tests.json"}
# the halt reasons that say a finding could not be settled; any other is a cause outside the review
UNSETTLED = ("fix-failed", "plan-gap", "practice-unresolved", "revise-failed")


def carried_id(ctx, key: tuple) -> str | None:
    """The stage finding's ID, if any, for the phase finding at (pass, round, index)."""
    return load_json(os.path.join(ctx.pdir, NAMES[key[:2]]))["findings"][key[2]].get("carried_id")


def mark(ctx, keys: list[tuple], status: str) -> None:
    entries = phase_record(ctx).get("findings", [])
    save_findings(ctx, [{**x, "status": status} if review.entry_key(x) in keys else x for x in entries])


def save_findings(ctx, entries: list[dict]) -> None:
    path = os.path.join(ctx.pdir, "phase.json")
    save_json(path, set_findings(load_json(path), entries))


def settle_failed(ctx, keys: list[tuple], reason: str, open_choice: bool) -> list[tuple]:
    """Records `unresolved` for the carried findings of keys, each (pass, round, index); returns the keys left to the
    usual path: other findings, open choices and outside failures."""
    settled = [] if open_choice or reason not in UNSETTLED else [k for k in keys if carried_id(ctx, k) is not None]
    if settled:
        mark(ctx, settled, "unresolved")
        say(f"review: {', '.join(f'{p} {i}' for p, _, i in settled)} unresolved: {reason}")
    return [k for k in keys if k not in settled]


def revise_carried(ctx, ask: dict, pair: dict, keys: list[tuple]) -> None:
    """Halt revise-failed unless the revision stands; question on an open choice, build-error on a failed process. A
    rejected revision is undone before the call is recorded, as nothing is recorded in a plan that fails its checks."""
    before = gated("plan files", plan_docs, ctx.plan_dir)
    try:
        res = call(ctx, ask, pair)
    except Halt as h:
        if not h.final:
            gated("undo the revision", undo_revision, ctx, before)
        raise
    report = res["report"] or {}
    stands = (report.get("result") == "revised" and not plan_check(ctx)
              and _authored(gated("plan files", plan_docs, ctx.plan_dir)) != _authored(before))
    if not stands:
        gated("undo the revision", undo_revision, ctx, before)
    keep_handoff(ctx, res, not stands)
    record_charged(ctx, ask["what"], res["pair"], res, {})
    if res["process_exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])
    if report.get("result") == "escalate" and report.get("open_choice"):
        raise Halt("question", f"{(report['reason'] or {}).get('why')}\n{ask['extra'][0]}")
    if not stands:
        raise Halt("revise-failed", "the revision of a carried finding does not stand")
    _remember_rebuild(ctx, before, keys)


def _remember_rebuild(ctx, before, keys):
    stages = read_stages(ctx)
    old = {sid: before.get(os.path.join(ctx.pdir, f"{sid}.json")) for sid in stages}
    briefs = {sid: s["brief"] for sid, s in old.items() if s and s["record"].get("commit")
              and s["brief"]["revision"] < stages[sid]["brief"]["revision"]}
    added = [sid for sid, s in old.items() if s is None]
    if not briefs and not added:
        return
    rebuild = {"ids": [carried_id(ctx, k) for k in keys], "briefs": briefs, "added": added}
    path = os.path.join(ctx.pdir, "phase.json")
    doc = load_json(path)
    save_json(path, {**doc, "record": {**doc["record"], "review_rebuild": rebuild}})


def _authored(docs):
    return {path: authored(doc) for path, doc in docs.items()}


def undo_revision(ctx, before: dict[str, dict]) -> None:
    """Restores the plan files' authored content from before, plan_docs' answer taken before the revision; removes the
    stage files the revision added and keeps the records."""
    folders = dict.fromkeys(map(os.path.dirname, before))
    present = itertools.chain.from_iterable(
        [os.path.join(d, n) for n in filter(STAGE_FILE.fullmatch, os.listdir(d))] for d in folders)
    for path in [p for p in present if p not in before]:
        os.remove(path)
    for path, old in before.items():
        now = plan_doc(path)
        restored = _with_record_of(old, now or old)
        if restored != now:
            save_json(path, restored)


def _with_record_of(old, now):
    """old with the record of now, and old's brief_by marker, which a reviser's call takes off."""
    if "record" not in old:
        return old
    marked = {k: v for k, v in old["record"].items() if k == "brief_by"}
    return {**old, "record": {**now.get("record", old["record"]), **marked}}


def recheck(ctx, sid: str, build: dict, fix: bool) -> dict:
    pair = {**{k: build[k] for k in ("tool", "model", "effort")}, "premium": False, "cap_usd": None}
    return record_charged(ctx, sid, pair, {"exit": 0, "tokens": 0, "cost": 0, "seconds": None, "started": None},
                          {"fix": fix, "role": "builder", "origin": "recheck"})


def restore_committed(ctx, sid: str, brief: dict) -> None:
    """Commits stage sid's committed code with brief at a new revision, gated with no model call; Halt if the gate
    fails."""
    gated("restore committed code", restore, ctx)
    path = os.path.join(ctx.pdir, f"{sid}.json")
    stage = load_json(path)
    rec = stage["record"]
    build = next(x for x in reversed(rec["attempts"]) if x["commit"] == rec["commit"])
    kept = {**brief, "revision": max(brief["revision"], stage["brief"]["revision"])}
    save_json(path, settle_stage(stage, rec.get("stage_review_findings", []), kept))
    say(f"stage {sid}: back to its committed version")
    logged = recheck(ctx, sid, build, fix=True)
    if logged["result"] != "accepted":
        raise Halt("build-error", f"the committed version of stage {sid} failed its gate again: {logged['why']}")
    gated("restore committed code", restore, ctx)
    sha = gated("commit", ctx.gate.commit, sid, ctx.settings["subject_suffix"], ctx.settings["trailers"])
    say(f"stage {sid}: committed {sha}")


def recover_rebuild(ctx, action) -> dict:
    claim(ctx)
    record = phase_record(ctx)
    rebuild = record["review_rebuild"]
    if why := action.args["why"]:
        _note_rebuild_failure(ctx, rebuild["ids"], why)
    stages = read_stages(ctx)
    for sid in build_order(stages):
        stage = stages[sid]
        if not in_review_rebuild(record, sid) or stage_status(stage) == "done":
            continue
        try:
            if sid in rebuild["briefs"]:
                restore_committed(ctx, sid, rebuild["briefs"][sid])
            elif not stage["record"].get("commit"):
                gated("drop the added stage", os.remove, os.path.join(ctx.pdir, f"{sid}.json"))
        except Halt as h:
            raise h.at("build", sid)
    gated("restore committed code", restore, ctx)
    gated("render recovered plan", ctx.planning.render_plan, ctx.plan_dir)
    clear_rebuild(ctx)
    return {}


def _note_rebuild_failure(ctx, ids, why):
    note = f"\nPhase review rebuild failed: {why}"
    for sid, stage in read_stages(ctx).items():
        rows = stage["record"].get("stage_review_findings", [])
        updated = [{**r, "tried": r["tried"] + note} if r["id"] in ids and not r["tried"].endswith(note) else r
                   for r in rows]
        if rows != updated:
            save_json(os.path.join(ctx.pdir, f"{sid}.json"), settle_stage(stage, updated, None))


def clear_rebuild(ctx) -> None:
    path = os.path.join(ctx.pdir, "phase.json")
    doc = load_json(path)
    if "review_rebuild" in doc["record"]:
        save_json(path, {**doc, "record": {k: v for k, v in doc["record"].items() if k != "review_rebuild"}})
