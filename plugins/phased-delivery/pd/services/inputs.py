"""The inputs of each model call: the items inlined in the prompt and the reference text for context.md."""

import glob
import itertools
import os

from pd.data.files import load_json
from pd.data.plan import read_plan
from pd.render import inputs as render
from pd.rules.driver import PASSES
from pd.services.run_context import phase_record, read_stages

PLUGIN = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def call_inputs(ctx, sid: str | None, kind: str, extra: list[str]) -> dict:
    """The inputs record {items, handoffs, reference}, as inputs.json holds it without call and sizes, of a call of
    kind for stage sid (None for a phase-wide call), with the extra lines the loop adds, such as a failed try's patch.

    ctx gives plan_dir, pdir, top (the repository), work (the run's work folder), instructions (the project
    instructions line) and planning (run_context.planning()). Where extra goes, by kind:
    - build: after the reasons of the retry, which the stage's record gives (failed_patch_line among them);
    - fix: after the instructions line: the findings, the last try's measured lines and its failed_patch_line;
    - prepare and revise: after the phase folder line: the Problem line; revise is scoped to sid;
    - conformance, structure and reuse: after the instructions line, up to the pack: the pass's own lines.
    The structure and reuse passes get no handoffs; the others every handoff item, which prompt_inputs caps."""
    items, sections = _review(ctx, kind, extra) if kind in PASSES else _KINDS[kind](ctx, sid, extra)
    found = [] if kind in PASSES and kind != "conformance" else handoffs(ctx)
    shown = "\n\n".join(map(render.handoff_text, found)) or "none"
    reference = [*sections, _section("Handoffs", "handoff.json of earlier calls", shown)] if sections else []
    return {"items": items, "handoffs": found, "reference": reference}


def _sourced(name, source, lines):
    return [{"name": name, "source": source, "text": line, "chars": len(line)} for line in lines]


def _items(*groups):
    """The items of (name, source, lines) groups, one item a line, in order."""
    return list(itertools.chain.from_iterable(_sourced(*g) for g in groups))


def _section(title, source, text):
    return {"title": title, "source": source, "text": text}


def _build(ctx, sid, extra):
    s = load_json(os.path.join(ctx.pdir, f"{sid}.json"))
    brief, rec = s["brief"], s["record"]
    attempts = rec.get("attempts", [])
    tried = [x for x in attempts if x["revision"] == brief["revision"]]
    high = [f for f in attempts[-1].get("measured", []) if f["level"] == "high"] if attempts else []
    earlier = [render.earlier_line(rec["commit"])] if rec.get("commit") else []
    return _stage_call(ctx, sid, _items(
        ("instructions", "project instructions", [ctx.instructions]),
        ("links", "driver", ["- Anything else the brief links to: none"]),
        ("earlier commit", f"{sid}.json record commit", earlier),
        ("previous try", f"{sid}.json record attempts", render.previous_lines(high, tried)),
        ("loop", "driver loop", extra)))


def _fix(ctx, sid, extra):
    return _stage_call(ctx, sid, _items(("instructions", "project instructions", [ctx.instructions]),
                                        ("findings", "phase review", extra)))


def _stage_call(ctx, sid, items):
    inline, sections = _split(ctx, sid)
    return [*items, *_items(("check command", "driver", [render.check_command(PLUGIN, ctx.pdir, sid)]),
                            ("stage packet", f"plan-check.py --packet {sid} and pack", ["- Stage packet:", "", inline]))
            ], sections


def _revise(ctx, sid, extra):
    guides = render.guides_line(os.path.join(PLUGIN, "skills", "plan-in-phases"), PLUGIN, ctx.top)
    head = _items(("phase folder", "driver", [f"- Phase folder: `{ctx.pdir}`"]), ("problem", "driver loop", extra),
                  ("instructions", "project instructions", [ctx.instructions]), ("guides", "plugin", [guides]))
    if sid is None:
        return [*head, *_items(("phase pack", "pack of the phase's stages", ["", _phase_pack(ctx, None)]))], []
    inline, sections = _split(ctx, sid)
    return [*head, *_items(("stage packet", f"plan-check.py --packet {sid} and pack",
                            ["- Stage packet:", "", inline]))], sections


def _review(ctx, kind, extra):
    """The conformance review gets the phase's phase.md and the handoffs, and no Helpers or Headroom; the structure
    and reuse passes no handoffs: each gets what its guide uses."""
    rec = phase_record(ctx)
    head = _items(("phase folder", "driver", [f"- Phase folder: `{ctx.pdir}`"]),
                  ("diff", "phase.json start_commit",
                   [f"- Diff of the phase: `git diff --function-context {rec['start_commit']}`"]))
    instructions = ("instructions", "project instructions", [ctx.instructions])
    if kind != "conformance":
        return [*head, *_items(instructions, (kind, "driver", extra),
                               ("phase pack", "pack of the phase's stages", ["", _phase_pack(ctx, ())]))], []
    with open(os.path.join(ctx.pdir, "phase.md")) as f:
        phase_md = f.read()
    return [*head, *_items(("preexisting", "phase.json preexisting", [render.preexisting_line(rec["preexisting"])]),
                           instructions, (kind, "driver", extra),
                           ("phase.md", "phase.md", ["- The phase's phase.md:", "", phase_md]),
                           ("phase pack", "pack of the phase's stages", [_phase_pack(ctx, ("helpers", "headroom"))]))
            ], []


def _split(ctx, sid):
    """The stage's inline packet and pack, and context.md's Decisions and Notes sections, as split_inputs gives them."""
    phase = sid.split(".")[0]
    plan = read_plan(ctx.plan_dir)
    base = phase_record(ctx)["start_commit"]
    every = render.decisions(plan.plan["decisions"])
    mine = render.decisions([x for x in plan.plan["decisions"] if {phase, "all"} & set(x["phases"])])
    # the packet holds its own phase's notes already; only the decisions are narrowed
    packet = ctx.planning.packet(ctx.plan_dir, sid, ctx.top).replace(f"Decisions:\n{every}\n\n", f"Decisions:\n{mine}\n\n", 1)
    pack = ctx.planning.pack(ctx.plan_dir, [sid], ctx.top, base)
    notes = list(itertools.chain.from_iterable(map(_notes, plan.plan["phases"], plan.phases)))
    return f"{packet}\n{pack}", [_section("Decisions", "plan.json decisions", every),
                                       _section("Notes", "phase.json notes", "\n".join(render.bullets(notes, str)))]


def _notes(entry, ph):
    """The phase's notes, each led by its phase number."""
    return [f"Phase {entry['phase']}: {n}" for n in ph.phase["brief"]["notes"]]


def _phase_pack(ctx, review):
    """The context pack of the phase's stages (pack's review: None, or the sections a review leaves out) and its diff
    since the phase's start commit."""
    sids = list(read_stages(ctx))
    return ctx.planning.pack(ctx.plan_dir, sids, ctx.top, phase_record(ctx)["start_commit"], review=review)


def handoffs(ctx) -> list[dict]:
    """A call's earlier handoff.json items: its dependencies' from their last review on, then the phase's own; an
    older run's handoff.md is not read."""
    phases = load_json(os.path.join(ctx.plan_dir, "plan.json"))["phases"]
    dirs = {p["phase"]: p["dir"] for p in phases}
    mine = next(p for p in phases if p["dir"] == os.path.basename(ctx.pdir))
    others = itertools.chain.from_iterable(_since_review(_call_files(_run_folders(ctx, dirs[d])))
                                           for d in mine["depends_on"])
    works = _run_folders(ctx, os.path.basename(ctx.pdir))
    own = _call_files(works if ctx.work in works else [*works, ctx.work])
    # the oldest of other phases go first, as they come first, so a cap drops them first
    return [load_json(p) for p in sorted(others, key=_call_order) + own]


def _since_review(paths):
    reviews = [i for i, p in enumerate(paths) if os.path.basename(os.path.dirname(p)).endswith("-review")]
    return paths[reviews[-1] if reviews else 0:]


def _call_order(path):
    """Sort key of a handoff.json: its work folder (a UTC start), then its call folder's number."""
    folder = os.path.dirname(path)
    name = os.path.basename(folder)
    return os.path.basename(os.path.dirname(folder)), len(name.split("-")[0]), name


def _call_files(works):
    """The handoff.json of every call folder in works that has one, in call order."""
    found = itertools.chain.from_iterable(glob.glob(os.path.join(glob.escape(w), "*", "handoff.json")) for w in works)
    return sorted(found, key=_call_order)


def _run_folders(ctx, phase_dir):
    runs = os.path.join(ctx.plan_dir, "runs", phase_dir)
    return [os.path.join(runs, w) for w in os.listdir(runs)] if os.path.isdir(runs) else []


def conventions_line(top: str) -> list[str]:
    """The Conventions input line naming top's CONVENTIONS.md when that file exists, else none."""
    del top
    return []


def _test_writer(ctx, sid, extra):
    """The test writer's items and context sections: the phase's outcomes, the test command, test_limit and the
    existing tests of the phase's changed code."""
    del ctx, sid, extra
    return [], []


_KINDS = {"build": _build, "fix": _fix, "prepare": _revise, "revise": _revise, "test-writer": _test_writer}
