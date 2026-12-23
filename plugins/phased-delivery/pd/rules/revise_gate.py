"""The gate of a revise after a review: each now finding answered by its id, by changed entries or a cited line,
with the finding's repository files opened.

FITS pairs each kind of answer with the reviewer check's verdicts for it.

Pure: no file, process or clock access; pd.services reads the plan's entries and the step's tool uses.
"""

import shlex
from os.path import normpath

FITS = {"changed": ("resolved", "not resolved"), "disputed": ("withdrawn", "upheld")}  # (settles it, leaves it open)


def first_verdicts(verdicts: list[dict]) -> dict:
    """{finding id: the check's first verdict for it}."""
    return {v["id"]: v for v in reversed(verdicts)}


def revise_problems(findings: list[dict], answers: list[dict], changed: list[str], unread: list[str],
                    tool: str) -> list[dict]:
    """The gate's problems with answers, each naming a finding id: findings the now findings the revise answers,
    answers its finding_answers, changed the entry keys changed since the review, unread the listed repository files the
    step did not read, as the findings spell them, tool the tool of the revise's call."""
    first = {}
    for a in answers:
        first.setdefault(a["id"], a)
    msgs = []
    for f in findings:
        found = (_answer_msg(first.get(f["id"]), changed), _unopened_msg(f, unread, tool))
        msgs += [f"{f['id']}: {m}" for m in found if m]
    known = {f["id"] for f in findings}
    seen = set()
    for a in answers:
        if a["id"] not in known:
            msgs.append(f"{a['id']}: no such finding to answer")
        elif a["id"] in seen:
            msgs.append(f"{a['id']}: answered twice")
        seen.add(a["id"])
    return [{"file": "", "where": "finding_answers", "kind": "answers", "level": "error", "msg": m} for m in msgs]


def _unopened_msg(f, unread, tool):
    unopened = [p for p in f.get("files", []) if p in unread]
    if not unopened:
        return ""
    # a spelling such as `missing/../x` names a file that cat would not open
    operands = map(normpath, unopened)
    named = shlex.join("./-" if p == "-" else p for p in operands)  # cat reads `-` as its input
    command = f"run `cat -- {named}` as its own command"
    how = command if tool == "codex" else "read each with the Read tool"
    return f"the step did not open {', '.join(unopened)}; no supported completed read was found, so {how}"


def _answer_msg(answer, changed):
    if answer is None:
        return "has no answer; answer it as changed or disputed"
    if answer["answer"] == "disputed":
        path, _, line = answer["line"].rpartition(":")
        ok = bool(path) and line.isdigit() and int(line) > 0
        return "" if ok else "a disputed answer needs a path:line that shows the finding is false"
    if not answer["entries"]:
        return "a changed answer names no entry"
    stale = [e for e in answer["entries"] if e not in changed]
    return f"entries did not change: {', '.join(stale)}" if stale else ""
