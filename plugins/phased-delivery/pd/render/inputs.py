import itertools
import json
import os

from pd.rules.driver import finding_line
from pd.rules.plan_entries import plan_slice

HANDOFF_CAP, INLINE_HANDOFFS_CAP, HANDOFFS_CAP = 50, 150, 300
STAGE_KINDS = ("build", "fix", "revise", "stage-review", "stage-repair")


def bullets(items, fmt) -> list[str]:
    return [f"- {fmt(x)}" for x in items] or ["none"]


def nested(title: str, items, fmt) -> list[str]:
    """`- title:` with the bullets of items under it, indented, or `none`."""
    return [f"- {title}:", *(f"  {line}" for line in bullets(items, fmt))]


def slice_line(plan: dict, phase: str) -> str:
    cut = plan_slice(plan, phase)
    return f"- Plan slice: {json.dumps(cut)}"


def outline_lines(sid: str, stages: dict, phase_brief: dict) -> list[str]:
    keys = ("title", "kind", "order", "files", "provides", "uses")
    others = [{"id": i, **{k: s["brief"].get(k) for k in keys}} for i, s in stages.items() if i != sid]
    return [f"- Stage outline: {json.dumps(stages[sid]['brief'])}", f"- Phase brief: {json.dumps(phase_brief)}",
            *nested("Other stages", others, json.dumps)]


def unbuilt_lines(unbuilt: list[tuple[str, list[tuple[str, str]], list[str]]]) -> list[str]:
    """One line per stage of unbuilt_stages: - Not built yet: 01.1, creates `a.py`, provides `load`."""
    lines = []
    for sid, writes, contracts in unbuilt:
        work = [*(f"{action}s `{path}`" for action, path in writes), *(f"provides `{name}`" for name in contracts)]
        lines.append(f"- Not built yet: {', '.join([sid, *work])}")
    return lines


def outcome_line(x: dict) -> str:
    return f"{x['id']} {x['title']}: {x['observable']} Check: {x['how_to_check']}"


def importer_line(hit: tuple[str, list[str]]) -> str:
    return f"`{hit[0]}` imports " + ", ".join(f"`{p}`" for p in hit[1])


def decision_line(x: dict) -> str:
    return f"{x['id']}: {x['text']} Reason: {x['reason']}"


def decisions(found: list[dict]) -> str:
    return "\n".join(bullets(found, decision_line))


def join_handoffs(texts: list[str], cap: int) -> str:
    """texts, oldest first, under `Handoffs from earlier sessions:`, the oldest dropped to keep them under cap
    lines; '' for none."""
    sizes = [len(t.splitlines()) for t in texts]
    dropped = next(i for i in range(len(texts) + 1) if sum(sizes[i:]) <= cap)
    note = [f"({dropped} earlier handoffs dropped to keep them under {cap} lines)"] if dropped else []
    return "\n\nHandoffs from earlier sessions:\n\n" + "\n\n".join(note + texts[dropped:]) if texts else ""


def handoff_text(item: dict) -> str:
    """A handoff.json item under its call's header, cut to HANDOFF_CAP lines with the cut noted."""
    number, name = os.path.basename(item["folder"]).split("-", 1)
    cut = len(item["lines"]) - HANDOFF_CAP
    # the call's number tells two rounds' handoffs of one step apart
    head = f"Handoff from {name} (call {number})" + (" (failed try)" if item["failed"] else "") + ":"
    return "\n".join([head, *item["lines"][:HANDOFF_CAP], *([f"({cut} more lines cut)"] if cut > 0 else [])])


def prompt_inputs(record: dict, kind: str, sid: str | None) -> tuple[list[str], str | None, str]:
    """The record's input lines, context.md text (None without one) and rendered handoffs ('' for none) for a call
    of kind for stage sid. A stage call inlines its own phase's handoffs under INLINE_HANDOFFS_CAP; a phase-wide
    call every handoff under HANDOFFS_CAP; each follows the last input item."""
    staged = kind in STAGE_KINDS and sid is not None
    found = [h for h in record["handoffs"] if h["phase"] == sid.split(".")[0]] if staged else record["handoffs"]
    handoffs = join_handoffs([handoff_text(h) for h in found], INLINE_HANDOFFS_CAP if staged else HANDOFFS_CAP)
    lines = [x["text"] for x in record["items"]]
    sections = [(x["title"], x["text"]) for x in record["reference"]]
    return [*lines[:-1], lines[-1] + handoffs], reference_text(sid, sections) if sections else None, handoffs


def reference_text(sid: str, sections: list[tuple[str, str]]) -> str:
    """context.md: sections, (title, text) pairs, under numbered headings listed with their first lines at the top."""
    blocks = [[f"## {n}. {title}", "", *text.rstrip("\n").splitlines(), ""] for n, (title, text) in enumerate(sections, 1)]
    # the title, a blank line, the list and a blank line come before the first heading
    starts = itertools.accumulate([len(sections) + 4] + [len(b) for b in blocks[:-1]])
    listed = [f"{n}. {title} (line {start})" for n, ((title, _), start) in enumerate(zip(sections, starts), 1)]
    return "\n".join([f"# Reference for {sid}", "", *listed, "", *itertools.chain.from_iterable(blocks)])


def previous_lines(high: list[dict], tried: list[dict] | tuple = ()) -> list[str]:
    """The lines naming why the last of tried, this revision's tries, failed, with each failed check's command and
    output tail, then the previous attempt's high measured findings; each or none."""
    last = tried[-1] if tried and tried[-1]["result"] in ("failed", "rejected") else {}
    tails = ["\n    ".join([f"  - {c['cmd']}", *c["tail"].splitlines()]) for c in last.get("checks", []) if c["exit"]]
    failed = [f"- Previous try failed: {last['why']}", *tails] if last else []
    return failed + (["- Previous attempt measured:", *map(finding_line, high)] if high else [])


def failed_patch_line(path: str) -> str:
    return f"- Failed try's diff: `{path}`"


def recheck_line(held: list[str]) -> str:
    return "- Re-check: " + ", ".join(held)


def earlier_line(commit: str) -> str:
    return (f"- Earlier commit: `{commit}` built this stage from an earlier brief; rebuild it against the brief in "
            "the packet")


# The commands run with -P: from a checkout of this plugin the current directory would put its pd before plugin's.
def check_command(plugin: str, pdir: str, sid: str) -> str:
    """The line naming the command that runs the stage's checks, which the gate reuses when it passed."""
    return f"- Check command: `PYTHONPATH={plugin} python3 -P -m pd.cli.build_check checks {pdir} {sid}`"


def guides_line(skills: str, plugin: str, top: str) -> str:
    return (f"- The plugin's guides (absolute paths): `{skills}` holds revising.md and the field guides; "
            f"the plan check is `PYTHONPATH={plugin} python3 -P -m pd.cli.plan_check`; the repository is `{top}`")


def preexisting_line(paths: list[str]) -> str:
    return ("- Edits that were present before the phase and are not part of it: "
            + (", ".join(f"`{p}`" for p in paths) or "none"))


def review_lines(asked: list[dict]) -> list[str]:
    """Each review item, or each finding with its `id` added, under its id."""
    return [_asked_line(x) for x in asked]


def _asked_line(x):
    if "action" not in x:
        return f"- {x['id']} ({x['kind']}): {x['evidence']}"
    return finding_entry(x, f"- {x['id']}: ")


def finding_entry(f: dict, head: str) -> str:
    """A finding's type and place after `head`, then its Evidence and Action."""
    return (f"{head}`{f['type']}` at `{f['file']}:{f['line']}`\n    - Evidence: {f['evidence']}\n"
            f"    - Action: {f['action']}")
