"""A call's inputs: the inline part its stage always needs, and context.md, the reference file of the full packet,
the whole pack and every handoff."""

import importlib.util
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


def split_inputs(plan_dir, sid, repo, base, handoffs):
    """The stage's inputs as a Split; HANDOFFS are (phase, text) pairs, oldest first."""
    # mock: today's packet, pack and handoffs, all inline; 06.4 splits them
    texts = [text for _, text in handoffs]
    joined = "\n\nHandoffs from earlier sessions:\n\n" + "\n\n".join(texts) if texts else ""
    return Split("\n".join([plan_check.packet(plan_dir, sid, repo), plan_check.pack(plan_dir, [sid], repo, base)
                            + joined]))


def write_inputs(folder, inputs):
    """Write FOLDER/inputs.md from INPUTS, and FOLDER/context.md from a Split among them: (inputs.md's text, path)."""
    given = "\n## Inputs\n\n" + "\n".join(inputs) + "\n"
    path = os.path.join(folder, "inputs.md")
    with open(path, "w") as f:
        f.write(given)
    for split in [x for x in inputs if isinstance(x, Split)]:
        with open(os.path.join(folder, "context.md"), "w") as f:
            f.write(split.reference)
    return given, path
