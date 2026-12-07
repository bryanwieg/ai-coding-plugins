"""The inputs of each model call: the items inlined in the prompt and the reference text for context.md."""

import glob
import itertools
import os

from pd.data.files import load_json
from pd.data.plan import read_plan
from pd.render import inputs as render
from pd.rules.driver import PASSES
from pd.services.run_context import phase_record, read_stages

HANDOFFS_CAP, INLINE_HANDOFFS_CAP = 300, 150
PLUGIN = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def call_inputs(ctx, sid: str | None, kind: str, extra: list[str]) -> dict:
    """The inputs record {items, handoffs, reference}, as inputs.json holds it without call and sizes, of a call of kind for stage sid (None for a phase-wide call), with
    the extra lines the loop adds, such as a failed try's patch.

    ctx gives plan_dir, pdir, top (the repository), work (the run's work folder), instructions (the project
    instructions line) and planning (run_context.planning()). Where extra goes, by kind:
    - build: after the reasons of the retry, which the stage's record gives (failed_patch_line among them);
    - fix: after the instructions line: the findings, the last try's measured lines and its failed_patch_line;
    - prepare and revise: after the phase folder line: the Problem line; revise is scoped to sid;
    - conformance, structure and reuse: after the instructions line, up to the pack: the pass's own lines."""
    lines, reference = _review(ctx, kind, extra) if kind in PASSES else _KINDS[kind](ctx, sid, extra)
    # shortcut: one item per prompt line and the whole context.md as one reference entry, until 03.4 sources them
    items = [{"name": "line", "source": "call_inputs", "text": line} for line in lines]
    sections = [{"title": "context.md", "source": "call_inputs", "text": reference}] if reference else []
    return {"items": items, "handoffs": [], "reference": sections}


def _build(ctx, sid, extra):
    s = load_json(os.path.join(ctx.pdir, f"{sid}.json"))
    brief, rec = s["brief"], s["record"]
    attempts = rec.get("attempts", [])
    tried = [x for x in attempts if x["revision"] == brief["revision"]]
    high = [f for f in attempts[-1].get("measured", []) if f["level"] == "high"] if attempts else []
    earlier = [render.earlier_line(rec["commit"])] if rec.get("commit") else []
    return _stage_call(ctx, sid, [ctx.instructions, "- Anything else the brief links to: none", *earlier,
                                  *render.previous_lines(high, tried), *extra])


def _fix(ctx, sid, extra):
    return _stage_call(ctx, sid, [ctx.instructions, *extra])


def _stage_call(ctx, sid, lines):
    inline, reference = _split(ctx, sid)
    return [*lines, render.check_command(PLUGIN, ctx.pdir, sid), "- Stage packet:", "", inline], reference


def _revise(ctx, sid, extra):
    guides = render.guides_line(os.path.join(PLUGIN, "skills", "plan-in-phases"), PLUGIN, ctx.top)
    head = [f"- Phase folder: `{ctx.pdir}`", *extra, ctx.instructions, guides]
    if sid is None:
        return [*head, "", _phase_pack(ctx, None)], None
    inline, reference = _split(ctx, sid)
    return [*head, "- Stage packet:", "", inline], reference


def _review(ctx, kind, extra):
    """The conformance review gets the phase's phase.md and the handoffs, and no Helpers or Headroom; the structure
    and reuse passes no handoffs: each gets what its guide uses."""
    rec = phase_record(ctx)
    diff = f"- Diff of the phase: `git diff --function-context {rec['start_commit']}`"
    if kind != "conformance":
        return [f"- Phase folder: `{ctx.pdir}`", diff, ctx.instructions, *extra, "", _phase_pack(ctx, (), False)], None
    with open(os.path.join(ctx.pdir, "phase.md")) as f:
        phase_md = f.read()
    return [f"- Phase folder: `{ctx.pdir}`", diff, render.preexisting_line(rec["preexisting"]), ctx.instructions,
            *extra, "- The phase's phase.md:", "", phase_md,
            _phase_pack(ctx, ("helpers", "headroom"))], None


def _split(ctx, sid):
    """The stage's inline packet, pack and own phase's handoffs, and context.md's text, as split_inputs gives them."""
    phase = sid.split(".")[0]
    plan = read_plan(ctx.plan_dir)
    base = phase_record(ctx)["start_commit"]
    every = render.decisions(plan.plan["decisions"])
    mine = render.decisions([x for x in plan.plan["decisions"] if {phase, "all"} & set(x["phases"])])
    # the packet holds its own phase's notes already; only the decisions are narrowed
    packet = ctx.planning.packet(ctx.plan_dir, sid, ctx.top).replace(f"Decisions:\n{every}\n\n", f"Decisions:\n{mine}\n\n", 1)
    pack = ctx.planning.pack(ctx.plan_dir, [sid], ctx.top, base)
    found = handoffs(ctx)
    own = render.join_handoffs([text for p, text in found if p == phase], INLINE_HANDOFFS_CAP)
    notes = list(itertools.chain.from_iterable(map(_notes, plan.plan["phases"], plan.phases)))
    reference = render.reference_text(sid, [("Decisions", every), ("Notes", "\n".join(render.bullets(notes, str))),
                                            ("Handoffs", "\n\n".join(t for _, t in found) or "none")])
    return "\n".join([packet, pack]) + own, reference


def _notes(entry, ph):
    """The phase's notes, each led by its phase number."""
    return [f"Phase {entry['phase']}: {n}" for n in ph.phase["brief"]["notes"]]


def _phase_pack(ctx, review, with_handoffs=True):
    """The context pack of the phase's stages (pack's review: None, or the sections a review leaves out), its diff
    since the phase's start commit, and, with_handoffs, every handoff."""
    sids = list(read_stages(ctx))
    pack = ctx.planning.pack(ctx.plan_dir, sids, ctx.top, phase_record(ctx)["start_commit"],
                             review=review)
    return pack + (render.join_handoffs([text for _, text in handoffs(ctx)], HANDOFFS_CAP) if with_handoffs else "")


def handoffs(ctx) -> list[tuple[str, str]]:
    """A call's earlier handoffs as (phase, text): its dependencies' from their last review on, then the phase's own."""
    phases = load_json(os.path.join(ctx.plan_dir, "plan.json"))["phases"]
    dirs = {p["phase"]: p["dir"] for p in phases}
    mine = next(p for p in phases if p["dir"] == os.path.basename(ctx.pdir))
    others = [(d, p) for d in mine["depends_on"] for p in _since_review(_call_files(_run_folders(ctx, dirs[d])))]
    works = _run_folders(ctx, os.path.basename(ctx.pdir))
    own = [(mine["phase"], p) for p in _call_files(works if ctx.work in works else [*works, ctx.work])]
    # the oldest of other phases go first, as they come first, so a cap drops them first
    return [(d, _text(p)) for d, p in sorted(others, key=lambda x: _call_order(x[1])) + own]


def _since_review(paths):
    reviews = [i for i, p in enumerate(paths) if os.path.basename(os.path.dirname(p)).endswith("-review")]
    return paths[reviews[-1] if reviews else 0:]


def _text(path):
    with open(path, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def _call_order(path):
    """Sort key of a handoff.md: its work folder (a UTC start), then its call folder's number."""
    folder = os.path.dirname(path)
    name = os.path.basename(folder)
    return os.path.basename(os.path.dirname(folder)), len(name.split("-")[0]), name


def _call_files(works):
    """The handoff.md of every call folder in works that has one, in call order."""
    found = itertools.chain.from_iterable(glob.glob(os.path.join(glob.escape(w), "*", "handoff.md")) for w in works)
    return sorted(found, key=_call_order)


def _run_folders(ctx, phase_dir):
    runs = os.path.join(ctx.plan_dir, "runs", phase_dir)
    return [os.path.join(runs, w) for w in os.listdir(runs)] if os.path.isdir(runs) else []


_KINDS = {"build": _build, "fix": _fix, "prepare": _revise, "revise": _revise}
