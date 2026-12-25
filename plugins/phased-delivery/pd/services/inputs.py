"""The inputs of each model call: the items inlined in the prompt and the reference text for context.md."""

import glob
import itertools
import os

from pd.data.files import load_json
from pd.data.plan import is_test, read_plan
from pd.render import inputs as render
from pd.rules.case_limit import phase_limit
from pd.rules.driver import PASSES
from pd.rules.gate import outside_folder, scope
from pd.rules.phase_tests import stage_tests
from pd.services.branch_cases import phase_charges
from pd.services.load import by_driver, concerns
from pd.services.run_context import gated, phase_number, phase_record, plan_rel, read_stages, say
from pd.services.sources import imported

BY_DRIVER = "- Brief written by: the driver, from the outline"  # format contract: stage-builder.md lists the line
PLUGIN = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def call_inputs(ctx, sid: str | None, kind: str, extra: list[str]) -> dict:
    """The inputs record {items, handoffs, reference}, as inputs.json holds it without call and sizes, of a call of
    kind for stage sid (None for a phase-wide call), with the extra lines the loop adds, such as a failed try's patch.

    ctx gives plan_dir, pdir, top (the repository), work (the run's work folder), instructions (the project
    instructions line) and planning (run_context.planning()). Where extra goes, by kind:
    - build: after the reasons of the retry, which the stage's record gives (failed_patch_line among them);
    - fix: after the instructions line: the findings, the last try's measured lines and its failed_patch_line;
    - prepare and revise: after the phase folder line: the Problem line; revise is scoped to sid;
    - conformance and structure: after the instructions line, up to the pack: the pass's own lines;
    - curator-check: the paths to answer for, listed as given.
    The structure pass gets no handoffs; the others every handoff item, which prompt_inputs caps."""
    # the driver's own work between two calls prints nothing else, so a slow read of the repository is seen as such
    say(f"{kind} {sid or 'phase'}: building the call's inputs")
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


def _conventions(ctx):
    return "conventions", "CONVENTIONS.md", conventions_line(ctx.top)


def _section(title, source, text):
    return {"title": title, "source": source, "text": text}


def _build(ctx, sid, extra):
    s = load_json(os.path.join(ctx.pdir, f"{sid}.json"))
    brief, rec = s["brief"], s["record"]
    attempts = rec.get("attempts", [])
    tried = [x for x in attempts if x["revision"] == brief["revision"]]
    high = [f for f in attempts[-1].get("measured", []) if f["level"] == "high"] if attempts else []
    earlier = [render.earlier_line(rec["commit"])] if rec.get("commit") else []
    driven = by_driver(s)
    held = concerns(brief, ctx.git, phase_record(ctx)["start_commit"], driven)
    return _stage_call(ctx, sid, _items(
        ("instructions", "project instructions", [ctx.instructions]), _conventions(ctx),
        ("links", "driver", ["- Anything else the brief links to: none"]),
        ("brief by", f"{sid}.json record brief_by", [BY_DRIVER] if driven else []),
        ("re-check", "stage concerns at the phase's start", [render.recheck_line(held)] if held else []),
        ("earlier commit", f"{sid}.json record commit", earlier),
        ("previous try", f"{sid}.json record attempts", render.previous_lines(high, tried)),
        ("loop", "driver loop", extra)))


def _fix(ctx, sid, extra):
    return _stage_call(ctx, sid, _items(("instructions", "project instructions", [ctx.instructions]),
                                        _conventions(ctx), ("findings", "phase review", extra)))


def _stage_call(ctx, sid, items):
    inline, sections = _split(ctx, sid)
    return [*items, *_items(("check command", "driver", [render.check_command(PLUGIN, ctx.pdir, sid)]),
                            ("stage packet", f"plan-check.py --packet {sid} and pack", ["- Stage packet:", "", inline]))
            ], sections


def _revise(ctx, sid, extra):
    guides = render.guides_line(os.path.join(PLUGIN, "skills", "plan-in-phases"), PLUGIN, ctx.top)
    head = _items(("phase folder", "driver", [f"- Phase folder: `{ctx.pdir}`"]), ("problem", "driver loop", extra),
                  ("instructions", "project instructions", [ctx.instructions]), _conventions(ctx),
                  ("guides", "plugin", [guides]))
    if sid is None:
        return [*head, *_items(("phase pack", "pack of the phase's stages", ["", _phase_pack(ctx, None)]))], []
    inline, sections = _split(ctx, sid)
    return [*head, *_items(("stage packet", f"plan-check.py --packet {sid} and pack",
                            ["- Stage packet:", "", inline]))], sections


def _review(ctx, kind, extra):
    """The conformance review gets the phase's phase.md and the handoffs, and no Helpers or Headroom; the structure
    pass no handoffs: each gets what its guide uses."""
    rec = phase_record(ctx)
    head = _items(("phase folder", "driver", [f"- Phase folder: `{ctx.pdir}`"]), _diff(rec))
    instructions = ("instructions", "project instructions", [ctx.instructions])
    if kind != "conformance":
        return [*head, *_items(instructions, _conventions(ctx), (kind, "driver", extra),
                               ("decisions", "plan.json decisions", _phase_decisions(ctx)),
                               ("phase pack", "pack of the phase's stages", ["", _phase_pack(ctx, ())]))], []
    with open(os.path.join(ctx.pdir, "phase.md")) as f:
        phase_md = f.read()
    return [*head, *_items(("preexisting", "phase.json preexisting", [render.preexisting_line(rec["preexisting"])]),
                           instructions, _conventions(ctx), (kind, "driver", extra),
                           ("phase.md", "phase.md", ["- The phase's phase.md:", "", phase_md]),
                           ("phase pack", "pack of the phase's stages", [_phase_pack(ctx, ("helpers", "headroom"))]))
            ], []


def _phase_decisions(ctx):
    phase = phase_number(ctx)
    mine = [x for x in read_plan(ctx.plan_dir).plan["decisions"] if {phase, "all"} & set(x["phases"])]
    return render.nested("Decisions of the phase", mine, render.decision_line)


def _diff(rec):
    return "diff", "phase.json start_commit", [
        f"- Diff of the phase: `git diff --function-context {rec['start_commit']}`"]


def _split(ctx, sid):
    """The stage's inline packet and pack, and context.md's Decisions and Notes sections, as split_inputs gives them."""
    phase = sid.split(".")[0]
    plan = read_plan(ctx.plan_dir)
    base = phase_record(ctx)["start_commit"]
    every = render.decisions(plan.plan["decisions"])
    mine = render.decisions([x for x in plan.plan["decisions"] if {phase, "all"} & set(x["phases"])])
    # the packet holds its own phase's notes already; only the decisions are narrowed
    packet = ctx.planning.packet(ctx.plan_dir, sid, ctx.top).replace(
        f"Decisions:\n{every}\n\n", f"Decisions:\n{mine}\n\n", 1)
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
    path = os.path.join(top, "CONVENTIONS.md")
    return [f"- Conventions: `{path}`"] if os.path.exists(path) else []


def changed_tests_lines(ctx, base):
    """The conformance input line of the existing tests the phase changed or removed since base, nested, or none."""
    paths = [p for p in ctx.git.changed_since(base) if is_test(p)]
    found = ctx.gate.measurer.changed_tests(ctx.top, base, paths)
    return render.nested("Tests the phase changed or removed", found,
                         lambda t: f"{t['file']}::{t['name']} ({t['change']})")


def _test_writer(ctx, sid, extra):
    """The test writer's items: the phase's outcomes, brief lines and diff, the test command, places_left, the
    existing tests of the phase's changed code, the Conventions line and, in a resumed call, the driver's send-back
    problems or the reviewer's cuts; no context sections."""
    del sid
    pj = load_json(os.path.join(ctx.pdir, "phase.json"))
    brief = pj["brief"]
    command = ctx.settings.get("test_command")
    return _items(
        _outcomes(ctx),
        ("brief", "phase.json brief", [*_brief_lines(brief), f"- Test budget: {brief['test_budget']}"]),
        _diff(pj["record"]),
        ("test command", "build.json test_command",
         [f"- Test command: `{command}`" if command else
          "- Test command: none; the driver runs no new test afterwards"]),
        ("test limit", "build.json test_limit less the phase's new cases", [f"- Test limit: {places_left(ctx)}"]),
        ("existing tests", "tracked test files importing changed code",
         render.nested("Existing tests", _existing_tests(ctx, pj["record"]["start_commit"]), render.importer_line)),
        _conventions(ctx), ("loop", "driver loop", extra)), []


def places_left(ctx) -> int:
    """The number of cases the test writer's tests may hold in all: the phase's allowance less the surviving new cases
    of the phase's commits before the writer's own, never below 0. Halts when a commit cannot be counted."""
    record = phase_record(ctx)
    writer = record.get("tests", {}).get("writer")
    tip = f"{writer['commit']}^" if writer and writer["commit"] else "HEAD"
    charges = gated("count the phase's test cases", phase_charges, ctx.git, record["start_commit"], tip)
    others = outside_folder(charges.get(os.path.relpath(ctx.pdir, ctx.top), {}), plan_rel(ctx))
    return max(0, phase_limit(ctx.settings) - sum(others.values()))


def _existing_tests(ctx, base):
    """(test file, the changed non-test files it imports) of each tracked Python or Go test file importing one."""
    changed = {p for p in ctx.git.changed_since(base) if not is_test(p)}
    tests = sorted(t for t in ctx.git.tracked() if is_test(t) and t.endswith((".py", ".go")))
    hits = [(t, sorted(changed & set(imported(ctx.top, t)))) for t in tests]
    return [(t, found) for t, found in hits if found]


def _outcomes(ctx):
    """The outcomes group: the plan outcomes whose phase is this phase, then the test files its tests stages wrote
    and the outcomes they cover."""
    number = phase_number(ctx)
    outcomes = [x for x in load_json(os.path.join(ctx.plan_dir, "plan.json"))["outcomes"] if x.get("phase") == number]
    files, covered = stage_tests(read_stages(ctx))
    required = ["- Test files the phase's tests stages wrote, required by the plan; never change them: "
                + ", ".join(f"`{f}`" for f in files)]
    line = [f"- Outcomes the phase's tests stages cover; count them as covered: {', '.join(covered)}"]
    listed = render.nested("Outcomes of the phase", outcomes, render.outcome_line)
    return "outcomes", "plan.json outcomes", [*listed, *(required if files else []), *(line if covered else [])]


def _brief_lines(brief):
    return [f"- Role: {brief['role']}", f"- Why: {brief['why']}", f"- After: {brief['after']}"]


def _test_reviewer(ctx, sid, extra):
    """The test reviewer's items: the phase's outcomes and brief lines, the phase and test patch files written in the
    run's work folder, the writer's report, its new tests and the existing tests the writer's commit did not create."""
    del sid, extra
    pj = load_json(os.path.join(ctx.pdir, "phase.json"))
    rec = pj["record"]
    writer = rec["tests"]["writer"]
    report = os.path.join(ctx.plan_dir, writer["folder"], "report.json")
    tests_patch, created = _tests_patch(ctx, writer["commit"])
    new = [t["test"] for t in load_json(report)["tests"]]
    existing = [hit for hit in _existing_tests(ctx, rec["start_commit"]) if hit[0] not in created]
    return _items(
        _outcomes(ctx),
        ("brief", "phase.json brief", _brief_lines(pj["brief"])),
        ("phase patch", "git diff of non-test files since start_commit",
         [f"- Phase diff, to Read: `{_phase_patch(ctx, rec)}`"]),
        ("test patch", "git diff of the writer's test commit", [f"- Test diff, to Read: `{tests_patch}`"]),
        ("writer report", "record.tests.writer folder", [f"- Writer report: `{report}`"]),
        ("new tests", "the writer report's tests", render.nested("New tests", new, "`{}`".format)),
        ("existing tests", "tracked test files importing changed code",
         render.nested("Existing tests", existing, render.importer_line))), []


def _phase_patch(ctx, rec):
    """test-review-phase.patch's path: the diff since start_commit of the changed non-test paths outside the plan
    folder, the caches, CONVENTIONS.md and the preexisting paths."""
    paths = [p for p in _changed_paths(ctx, rec["start_commit"], rec["preexisting"]) if not is_test(p)]
    return _saved(ctx, "test-review-phase.patch", ctx.git.patch(rec["start_commit"], paths))


def _changed_paths(ctx, base, preexisting):
    """The paths changed since base outside the plan folder, the caches, CONVENTIONS.md and the preexisting paths."""
    kept = {*preexisting, "CONVENTIONS.md"}
    inside = scope(ctx.git.changed_since(base), {"files": []}, False, [], plan_rel(ctx))[0]
    return [p for p in inside if p not in kept]


def _tests_patch(ctx, commit):
    """(test-review-tests.patch's path, the test files commit created): the diff from commit's parent of the test files
    changed since it; empty with no commit."""
    parent = f"{commit}^"
    paths = [p for p in ctx.git.changed_since(parent) if is_test(p)] if commit else []
    created = {p for p in paths if ctx.git.show(parent, p) is None}
    return _saved(ctx, "test-review-tests.patch", ctx.git.patch(parent, paths) if paths else ""), created


def _curator(ctx, sid, extra):
    del sid, extra
    first = load_json(os.path.join(ctx.plan_dir, "plan.json"))["phases"][0]
    base = load_json(os.path.join(ctx.plan_dir, first["dir"], "phase.json"))["record"]["start_commit"]
    changed = _changed_paths(ctx, base, phase_record(ctx)["preexisting"])
    paths = [p for p in changed if os.path.isfile(os.path.join(ctx.top, p))]
    script = os.path.join(PLUGIN, "scripts", "check-text.py")
    return _items(
        ("use", "driver", ["- Use: plan"]),
        ("base", "the first phase's phase.json start_commit", [f"- Base: {base}"]),
        ("paths", "git diff --name-only since the base", render.nested("Paths", paths, str)),
        ("check script", "plugin", [f"- Check script: `{script}`"])), []


def _curator_check(ctx, sid, paths):
    del sid
    patch = _saved(ctx, "curator-check.patch", ctx.git.patch("HEAD", paths))
    return _items(("diff", "git diff of the paths since HEAD", [f"- Diff: `{patch}`"]),
                  ("paths", "driver", render.nested("Paths", paths, str))), []


def _saved(ctx, name, text):
    """The path of name in the run's work folder, text written to it."""
    path = os.path.join(ctx.work, name)
    with open(path, "w") as f:
        f.write(text)
    return path


_KINDS = {"build": _build, "fix": _fix, "prepare": _revise, "revise": _revise, "test-writer": _test_writer,
          "test-reviewer": _test_reviewer, "curator": _curator, "curator-check": _curator_check}
