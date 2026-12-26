import itertools
import os

from pd.data.files import load_json, save_json
from pd.data.plan import STAGE_FILE
from pd.data.records import set_findings
from pd.rules import review
from pd.rules.stage_review import authored
from pd.services.calls import call, keep_handoff, record_charged
from pd.services.run_context import Halt, gated, phase_record, plan_check, plan_doc, plan_docs, say

NAMES = {("conformance", 1): "review.json", ("structure", 1): "review-structure.json",
         ("conformance", 2): "review-r2.json", ("structure", 2): "review-structure-r2.json",
         ("tests", 1): "review-tests.json"}
# the halt reasons that say a finding could not be settled; any other is a cause outside the review
UNSETTLED = ("fix-failed", "plan-gap", "practice-unresolved", "revise-failed")


def is_carried(ctx, key: tuple) -> bool:
    """Whether the finding at key, (pass, round, index), was carried over from a stage."""
    return "carried_id" in load_json(os.path.join(ctx.pdir, NAMES[key[:2]]))["findings"][key[2]]


def mark(ctx, keys: list[tuple], status: str) -> None:
    """Returns None, for the fix steps that end here."""
    entries = phase_record(ctx).get("findings", [])
    save_findings(ctx, [{**x, "status": status} if review.entry_key(x) in keys else x for x in entries])


def save_findings(ctx, entries: list[dict]) -> None:
    path = os.path.join(ctx.pdir, "phase.json")
    save_json(path, set_findings(load_json(path), entries))


def settle_failed(ctx, keys: list[tuple], reason: str, open_choice: bool) -> list[tuple]:
    """Records `unresolved` for the carried findings of keys, each (pass, round, index); returns the keys left to the
    usual path: other findings, open choices and outside failures."""
    settled = [] if open_choice or reason not in UNSETTLED else [k for k in keys if is_carried(ctx, k)]
    if settled:
        mark(ctx, settled, "unresolved")
        say(f"review: {', '.join(f'{p} {i}' for p, _, i in settled)} unresolved: {reason}")
    return [k for k in keys if k not in settled]


def revise_carried(ctx, ask: dict, pair: dict) -> None:
    """Halt revise-failed unless the revision stands; question on an open choice, build-error on a failed process. A
    rejected revision is undone before the call is recorded, as nothing is recorded in a plan that fails its checks."""
    before = gated("plan files", plan_docs, ctx.plan_dir)
    res = call(ctx, ask, pair)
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


def restore_committed(ctx, sid: str, brief: dict) -> None:
    """Commits stage sid's committed code with brief at a new revision, gated with no model call; Halt if the gate
    fails."""
    raise NotImplementedError
