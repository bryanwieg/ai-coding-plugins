"""plan-check's stage-shape rules and the gate's scaffold test: a work phase opens with a scaffold stage before
its internals stages (`layers`), a stage under 80 non-test lines sharing a file or contract with another of its
phase is flagged (`small-stage`), and a scaffold stage's mock bodies are not residue."""
import load

SMALL = 80  # estimated non-test lines under which a stage sharing work with another should merge into it


def shape_findings(plan, stages, pos):
    """Findings {file, where, kind, msg, level} of kinds `layers` (error) and `small-stage` (warning) of a full
    plan's stages, {stage id: stage file}, with POS each stage's build position."""
    built = {sid for sid, s in stages.items() if s["record"].get("commit")}
    ordered = sorted(stages, key=pos.get)
    phases = [(ph, {sid: stages[sid] for sid in ordered if stages[sid]["phase"] == ph["phase"]})
              for ph in plan["phases"]]
    return sum((layers(ph, staged, built) + small_stages(ph, staged, built) for ph, staged in phases), [])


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
    """A `small-stage` warning for each stage not yet built estimated under SMALL non-test lines that shares a
    file or a contract name with another stage of its phase."""
    found = []
    for sid, s in stages.items():
        shared = sorted(k for k, o in stages.items() if k != sid and touches(s["brief"]) & touches(o["brief"]))
        size = sum(load.MIDPOINTS[f["lines"]] for f in s["brief"]["files"] if not load.is_test(f["path"]))
        if sid not in built and shared and size < SMALL:
            found.append({"file": f"{ph['dir']}/{sid}.json", "where": sid, "kind": "small-stage", "level": "warning",
                          "msg": f"stage {sid} changes about {size} non-test lines and shares files or contracts "
                                 f"with {', '.join(shared)}; merge it into one of them"})
    return found


def touches(brief):
    """The file paths and contract names a stage works on."""
    return {f["path"] for f in brief["files"]} | {c["name"] for c in brief["provides"]} | set(brief["uses"])


def scaffold_stage(kind):
    """True for a stage of kind skeleton, interfaces or skeleton+interfaces."""
    return kind in ("skeleton", "interfaces", "skeleton+interfaces")
