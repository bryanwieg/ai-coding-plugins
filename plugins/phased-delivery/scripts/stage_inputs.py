"""A call's inputs: the inline part its stage always needs, and context.md, the reference file of the full packet,
the whole pack and every handoff."""

import importlib.util
import itertools
import os

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("plan_check", os.path.join(HERE, "plan-check.py"))
plan_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plan_check)


class Split(str):
    """The inline inputs; a str, so the prompt estimate counts only them. .reference is context.md's text."""

    def __new__(cls, text, reference=""):
        made = super().__new__(cls, text)
        made.reference = reference
        return made


HANDOFFS_CAP, INLINE_HANDOFFS_CAP, INLINE_PACK_CAP = 300, 150, 30000


def decision_line(x):
    return f"{x['id']}: {x['text']} Reason: {x['reason']}"


def join_handoffs(texts, cap):
    """TEXTS, oldest first, under `Handoffs from earlier sessions:`, the oldest dropped to keep them under CAP lines;
    '' for none."""
    sizes = [len(t.splitlines()) for t in texts]
    dropped = next(i for i in range(len(texts) + 1) if sum(sizes[i:]) <= cap)
    note = [f"({dropped} earlier handoffs dropped to keep them under {cap} lines)"] if dropped else []
    return "\n\nHandoffs from earlier sessions:\n\n" + "\n\n".join(note + texts[dropped:]) if texts else ""


def reference_text(sid, sections):
    """context.md: SECTIONS, (title, text) pairs, under numbered headings listed with their first lines at the top."""
    blocks = [[f"## {n}. {title}", "", *text.rstrip("\n").splitlines(), ""] for n, (title, text) in enumerate(sections, 1)]
    # the title, a blank line, the list and a blank line come before the first heading
    starts = itertools.accumulate([len(sections) + 4] + [len(b) for b in blocks[:-1]])
    listed = [f"{n}. {title} (line {start})" for n, ((title, _), start) in enumerate(zip(sections, starts), 1)]
    return "\n".join([f"# Reference for {sid}", "", *listed, "", *itertools.chain.from_iterable(blocks)])


def split_inputs(plan_dir, sid, repo, base, handoffs):
    """The stage's inputs as a Split; HANDOFFS are (phase, text) pairs, oldest first."""
    phase = sid.split(".")[0]
    plan, phases = plan_check.read_plan(plan_dir)
    bullets = plan_check.sibling("plan_render").bullets
    every = "\n".join(bullets(plan["decisions"], decision_line))
    mine = "\n".join(bullets([x for x in plan["decisions"] if {phase, "all"} & set(x["phases"])], decision_line))
    # the packet holds its own phase's notes already; only the decisions are narrowed
    packet = plan_check.packet(plan_dir, sid, repo).replace(f"Decisions:\n{every}\n\n", f"Decisions:\n{mine}\n\n", 1)
    pack = plan_check.pack(plan_dir, [sid], repo, base)
    inline_pack = pack if len(pack) <= INLINE_PACK_CAP else plan_check.pack(plan_dir, [sid], repo, base, INLINE_PACK_CAP)
    own = join_handoffs([text for p, text in handoffs if p == phase], INLINE_HANDOFFS_CAP)
    notes = list(itertools.chain.from_iterable([f"Phase {ph['phase']}: {n}" for n in pj["brief"]["notes"]]
                                               for ph, pj, _ in phases))
    reference = reference_text(sid, [("Decisions", every), ("Notes", "\n".join(bullets(notes, str))), ("Pack", pack),
                                     ("Handoffs", "\n\n".join(text for _, text in handoffs) or "none")])
    return Split("\n".join([packet, inline_pack]) + own, reference)


def write_inputs(folder, inputs):
    """Write FOLDER/inputs.md from INPUTS, and FOLDER/context.md from a Split among them: (inputs.md's text, path)."""
    context = os.path.join(os.path.abspath(folder), "context.md")
    references = [x.reference for x in inputs if isinstance(x, Split)]
    pointer = [f"- Reference: `{context}` holds every decision and note, the whole context pack and every handoff, "
               "each under a numbered heading listed at its top; read a section only when the inputs above do not "
               "answer a question."] if references else []
    given = "\n## Inputs\n\n" + "\n".join([*inputs, *pointer]) + "\n"
    path = os.path.join(folder, "inputs.md")
    with open(path, "w") as f:
        f.write(given)
    for reference in references[-1:]:
        with open(context, "w") as f:
            f.write(reference)
    return given, path
