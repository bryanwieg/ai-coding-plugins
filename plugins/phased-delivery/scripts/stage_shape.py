"""plan-check's stage-shape rules and the gate's scaffold test: a work phase opens with a scaffold stage before
its internals stages (`layers`), a stage under 80 non-test lines sharing a file or contract with another of its
phase is flagged (`small-stage`), and a scaffold stage's mock bodies are not residue."""


def shape_findings(plan, phases, built):
    """Findings {file, where, kind, msg, level} of kinds `layers` (error) and `small-stage` (warning) of a full
    plan's phases, [(phase entry, phase.json, {stage id: stage file})]; BUILT holds the stage ids already built."""
    return []  # mock: filled in by 06.2


def scaffold_stage(kind):
    """True for a stage of kind skeleton, interfaces or skeleton+interfaces."""
    return False  # mock: filled in by 06.3
