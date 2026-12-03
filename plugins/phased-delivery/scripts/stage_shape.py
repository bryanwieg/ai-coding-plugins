"""plan-check's stage-shape rules and the gate's scaffold test: a work phase opens with a scaffold stage before
its internals stages (`layers`), a stage under 80 non-test lines sharing a file or contract with another of its
phase is flagged (`small-stage`), a work phase under 150 non-test lines in a plan with other work phases is an
error (`small-phase`), a stage check naming a file a later stage of its phase edits is flagged (`check-later`),
and a scaffold stage's mock bodies are not residue."""
import re

import load

SMALL = 80  # estimated non-test lines under which a stage sharing work with another should merge into it
# Each phase pays its own prepare, review, passes and suite (reviews averaged about 5.7M tokens a phase in
# model-selector), so a work phase under this many estimated non-test lines merges into a neighbouring one.
SMALL_PHASE = 150


def shape_findings(plan, stages, pos):
    """Findings {file, where, kind, msg, level} of kinds `layers` (error) and `small-stage` (warning) of a full
    plan's stages, {stage id: stage file}, with POS each stage's build position."""
    built = {sid for sid, s in stages.items() if s["record"].get("commit")}
    ordered = sorted(stages, key=pos.get)
    phases = [(ph, {sid: stages[sid] for sid in ordered if stages[sid]["phase"] == ph["phase"]})
              for ph in plan["phases"]]
    work = [(ph, staged) for ph, staged in phases if ph["kind"] != "docs"]
    return sum((layers(ph, staged, built) + small_stages(ph, staged, built) + checks_later(ph, staged, built, pos)
                for ph, staged in phases), []) \
        + small_phases(work, built)


def layers(ph, stages, built):
    """A `layers` error for a work phase not yet built whose internals stages do not follow a scaffold stage."""
    if ph["kind"] == "docs" or built & set(stages):
        return []
    inner = [sid for sid, s in stages.items() if "internals" in s["brief"].get("kind", "").split("+")]
    first = next(iter(stages), None)
    if len(inner) < 2 or scaffold_stage(stages[first]["brief"].get("kind", "")):
        return []
    return [{"file": f"{ph['dir']}/{first}.json", "where": first, "kind": "layers", "level": "error",
             "msg": f"phase {ph['phase']} has {len(inner)} internals stages but opens with "
                    f"{stages[first]['brief'].get('kind')}; open it with a skeleton, interfaces or "
                    "skeleton+interfaces stage that lays down the files, signatures and mock bodies"}]


def small_stages(ph, stages, built):
    """A `small-stage` warning for each stage not yet built, other than a scaffold stage, estimated under SMALL
    non-test lines that shares a file or a contract name with another stage of its phase."""
    found = []
    for sid, s in stages.items():
        shared = sorted(k for k, o in stages.items() if k != sid and touches(s["brief"]) & touches(o["brief"]))
        lines = size(s["brief"])
        # a scaffold stage is small by design: the layers rule asks for it
        if sid not in built and shared and lines < SMALL and not scaffold_stage(s["brief"].get("kind", "")):
            found.append({"file": f"{ph['dir']}/{sid}.json", "where": sid, "kind": "small-stage", "level": "warning",
                          "msg": f"stage {sid} changes about {lines} non-test lines and shares files or contracts "
                                 f"with {', '.join(shared)}; merge it into one of them"})
    return found


def checks_later(ph, stages, built, pos):
    """A `check-later` warning for each stage not yet built whose check command names a file that a stage built after
    it in the phase edits: a fix reruns every check after the later stages, so the check fails on their change."""
    found = []
    for sid, s in stages.items():
        # test files are left out: a later stage turning on the tests a scaffold stage wrote is the intended flow
        named = {t.split("::")[0] for c in s["brief"].get("checks", []) for t in re.split(r"[\s'\"]+", c)
                 if "/" in t and not load.is_test(t.split("::")[0])}
        later = sorted({f["path"] for k, o in stages.items() if pos[k] > pos[sid] for f in o["brief"]["files"]} & named)
        if sid not in built and later:
            found.append({"file": f"{ph['dir']}/{sid}.json", "where": sid, "kind": "check-later", "level": "warning",
                          "msg": f"stage {sid}'s checks name {', '.join(later)}, which a later stage of the phase edits; "
                                 "a fix reruns these checks after it, so check only this stage's own files and tests"})
    return found


def size(brief):
    """A stage's estimated non-test lines: its files' line bucket midpoints."""
    return sum(load.MIDPOINTS[f["lines"]] for f in brief["files"] if not load.is_test(f["path"]))


def small_phases(work, built):
    """A `small-phase` error for each work phase not yet built estimated under SMALL_PHASE non-test lines, when the
    plan has another work phase it could merge into; the message names its neighbouring work phases."""
    found = []
    for i, (ph, stages) in enumerate(work):
        total = sum(size(s["brief"]) for s in stages.values())
        if len(work) < 2 or built & set(stages) or total >= SMALL_PHASE:
            continue
        near = " or ".join(n["phase"] for n, _ in work[max(i - 1, 0):i] + work[i + 1:i + 2])
        first = next(iter(stages), "")
        found.append({"file": f"{ph['dir']}/{first}.json" if first else f"{ph['dir']}/phase.json", "where": ph["phase"],
                      "kind": "small-phase", "level": "error",
                      "msg": f"phase {ph['phase']} changes about {total} non-test lines in {len(stages)} stage(s); "
                             f"each phase pays its own prepare and review, so merge it into phase {near}, as "
                             "stages grouped by area"})
    return found


def touches(brief):
    """The file paths and contract names a stage works on."""
    return {f["path"] for f in brief["files"]} | {c["name"] for c in brief["provides"]} | set(brief["uses"])


def scaffold_stage(kind):
    """True for a stage of kind skeleton, interfaces or skeleton+interfaces."""
    return kind in ("skeleton", "interfaces", "skeleton+interfaces")
