"""The rule on how much of a file one Read or shell call may print, and the hook that applies it."""

import json
import math
import os
import shlex
from collections.abc import Sequence
from itertools import chain

from pd.effects.codex_app import app_server_answer
from pd.effects.stream_reads import asked_spans, span
from pd.rules.citations import headings

FEW = 35  # lines one read may ask for anywhere
MOST = 150  # lines of the largest block one read may ask for
ROWS = 60  # blocks a refusal lists of one file
CLOSERS = (")", "]", "}", "{")
SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                      "scripts", "read-gate.py")


def refusal(top: str, event: dict, exempt: Sequence[str] = ()) -> str | None:
    """Why the PreToolUse event's call is refused, with each refused file's blocks as `first-last: line`; None when it
    may run. top is the repository; a read of a file in exempt, absolute paths, runs at any length."""
    whole = {os.path.realpath(path) for path in exempt}
    wide = {}
    asked = chain.from_iterable(span(top, *read) for read in asked_spans(top, event))
    for path, first, last in dict.fromkeys(asked):
        full = os.path.join(top, path)
        if os.path.realpath(full) not in whole and not _fits(full, first, last):
            wide.setdefault(path, []).append(f"{first}-{last}")
    if not wide:
        return None
    files = "\n\n".join(_described(top, path, ranges) for path, ranges in wide.items())
    return (f"Nothing was read. One read may ask for one block of at most {MOST} lines or at most {FEW} lines. Choose the "
            "blocks that hold the facts you need, and ask for all of them in one message, with anything else this call "
            f"was to print.\n\n{files}")


def _fits(path, first, last):
    return last - first < FEW or any(a <= first and last <= b and b - a < MOST
                                     for a, b, _ in _blocks(path, _lines(path)))


def _lines(path):
    # only "\n" ends a line, as where the asked ranges are counted
    with open(path, encoding="utf-8", errors="replace", newline="\n") as f:
        return list(f)


def _blocks(path, lines):
    """[(first, last, depth)] of a Markdown file's sections, or of another file's indented blocks."""
    if path.endswith(".md"):
        starts = [i + 1 for i, _, _ in headings(lines)]
        return [(a, b - 1, 0) for a, b in zip(starts, [*starts[1:], len(lines) + 1])]
    depths = [len(x) - len(x.lstrip()) if x.strip() else None for x in lines]
    closers = _closers(lines)
    found = [(i + 1, _end(depths, closers, i), d) for i, d in enumerate(depths) if d is not None and not closers[i]]
    return [(a, b, d) for a, b, d in found if b > a]


def _closers(lines):
    """Whether each line ends or carries on a block of its own depth, so opens none."""
    closers = [x.lstrip().startswith(CLOSERS) for x in lines]
    before = "}"  # lets a `{` on the first line open a block
    for i, line in enumerate(lines):
        if line.strip():
            if line.lstrip().startswith("{"):
                closers[i] = _continues(before, line)
            before = line
    return closers


def _continues(before, line):
    """Whether a `{` line belongs to the header that ends in the line before it."""
    outer, own = (len(x) - len(x.lstrip()) for x in (before, line))
    return outer > own or (outer == own and not before.lstrip().startswith("}"))


def _end(depths, closers, start):
    """The number of the last line of the block that the line at index start opens."""
    last = start
    for i in range(start + 1, len(depths)):
        if depths[i] is None:
            continue
        if depths[i] < depths[start] or (depths[i] == depths[start] and not closers[i]):
            break
        last = i
    return last + 1


def _described(top, path, ranges):
    lines = _lines(os.path.join(top, path))
    rows = [f"{a}-{b}: {lines[a - 1].rstrip()[:100]}" for a, b in _shown(_blocks(path, lines))]
    asked = ", ".join(ranges)
    return "\n".join([f"{path}, {len(lines)} lines; lines {asked} were asked for. Its blocks:", *rows])


def _shown(blocks):
    """(first, last) of the blocks a refusal lists: outermost levels first, while they fit in ROWS."""
    depths = sorted(d for _, _, d in blocks)
    cut = depths[ROWS] if len(depths) > ROWS else math.inf
    return [(a, b) for a, b, d in blocks if d < cut or d == depths[0]][:ROWS]


def _hook_command(exempt):
    return shlex.join(["python3", SCRIPT, *exempt])


def claude_hooks(exempt: Sequence[str] = ()) -> dict:
    return {"PreToolUse": [{"matcher": "Read", "hooks": [{"type": "command", "command": _hook_command(exempt)}]}]}


def codex_flags(repo: str, exempt: Sequence[str] = ()) -> list[str] | None:
    """The `-c` options giving codex the hook and trust in it alone; None without a usable `hooks/list` answer."""
    # a JSON string is also a TOML string, as long as it keeps non-ASCII characters unescaped
    command = json.dumps(_hook_command(exempt), ensure_ascii=False)
    hook = ["-c", f'hooks.PreToolUse=[{{matcher="Bash",hooks=[{{type="command",command={command}}}]}}]']
    answer = app_server_answer("hooks/list", {"cwds": [repo]}, hook)
    try:
        hooks = chain.from_iterable(entry["hooks"] for entry in answer["data"])
        listed = next(h for h in hooks if h["source"] == "sessionFlags")
        key, trusted = (json.dumps(listed[name], ensure_ascii=False) for name in ("key", "currentHash"))
    except (KeyError, TypeError, StopIteration):
        return None
    return [*hook, "-c", f"hooks.state={{{key}={{trusted_hash={trusted}}}}}"]
