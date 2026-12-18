"""The context pack of a list of stages: their cited code, sections and changes since a base commit."""

import ast
import itertools
import os

from pd.data.plan import is_test, read_plan_files
from pd.render.pack import fit_pack
from pd.render.plan import bullets
from pd.rules.citations import UNIT_MAX, WHERE
from pd.services.pack_sections import built_before, design_sections, plan_changes, sections
from pd.services.plan_check import Git, Runner
from pd.services.sources import relocated

PACK_CAP = 80000


def pack(plan_dir: str, sids: list[str], repo: str, base: str, review: tuple[str, ...] | None = None) -> str:
    """The context pack of those stages; ValueError for a stage not in the plan or a failing git. For a phase review,
    review names the sections it leaves out (helpers, headroom, definitions), and its changes show whole functions."""
    omit, cap = review or (), PACK_CAP
    plan, phases = read_plan_files(plan_dir)
    stages = dict(itertools.chain.from_iterable(found.items() for _, _, found in phases))
    unknown = [sid for sid in sids if sid not in stages]
    if unknown:
        raise ValueError(f"{', '.join(unknown)}: not a stage of the plan")
    briefs = [stages[sid]["brief"] for sid in sids]
    files = list(itertools.chain.from_iterable(b["files"] for b in briefs))
    cites = dict.fromkeys((x["where"], x["shows"]) for x in _context(briefs, "code_read"))
    paths = [f["path"] for f in files]
    git = Git(repo, Runner())
    found = {**{c: relocated(git, base, *c, paths) for c in cites}, **_test_helpers(repo, files)}
    cited = {WHERE.fullmatch(w.strip().strip("`")).group(1) for w, _ in cites}
    option = ["--function-context"] if review is not None else []
    changes = _changes_since(git, [*option, base, "--", *sorted(set(paths) | cited)], cap)
    extra = sections(plan_dir, git, base, files)
    design, missing = design_sections(repo, plan.get("docs", {}), _context(briefs, "design"))
    not_found = bullets([f"`{c[0]}` (shows `{c[1]}`)" for c, e in found.items() if e is None] + missing, str)
    keys = dict.fromkeys(e[::4] for e in found.values() if e)
    shown = list(itertools.chain.from_iterable(_file_blocks(k, found) for k in keys))
    parts = {**extra, "not_found": not_found, "design": design, "changes": [f"Changes since {base}:", changes or "none"],
             "plan_changes": plan_changes(git, phases, briefs),
             "built": [] if review is not None else built_before(git, stages, sids), **dict.fromkeys(omit)}
    return fit_pack(parts, shown, [], None if "definitions" in omit else extra["definitions"], cap)


def _context(briefs, key):
    """The briefs' context entries under key, in order; an outline, which has no context yet, gives its load
    citations as the code it reads."""
    return list(itertools.chain.from_iterable(b["context"][key] if "context" in b else _outline(b, key) for b in briefs))


def _outline(brief, key):
    if key != "code_read":
        return []
    load = brief["load"]
    return [*([load["pattern"]] if load["pattern"] else []), *load["relies_on"]]


def _test_helpers(top, files):
    """Excerpts, keyed like the citations, of the helpers of the Python test files the briefs edit."""
    tests = sorted({f["path"] for f in files if f["action"] == "edit" and f["path"].endswith(".py") and is_test(f["path"])})
    return dict(itertools.chain.from_iterable(_helpers(top, path).items() for path in tests))


def _helpers(top, path):
    """Excerpts of a Python test file's module-level functions not named test_*."""
    try:
        with open(os.path.join(top, path), errors="replace") as f:
            lines = f.read().splitlines()
        tree = ast.parse("\n".join(lines))
    except (OSError, SyntaxError, ValueError):
        return {}
    defs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("test_")]
    # a fixture's decorator is part of it
    spans = []
    for n in defs:
        first = min([n.lineno, *(d.lineno for d in n.decorator_list)])
        spans.append((first, n.end_lineno))
    return {(f"{path}:{a}-{b}", None): (path, a, b, lines, None) for a, b in spans if b - a < UNIT_MAX}


def _file_blocks(key, found):
    """(text, [citations]) of each merged span of the found excerpts of key, (path, base or None); a base
    excerpt is its own block apart from the file as it is now."""
    mine = {c: e for c, e in found.items() if e and e[::4] == key}
    lines = list(mine.values())[-1][3]
    as_of = f" as of {key[1]} (changed by this phase)" if key[1] else ""
    blocks = []
    for a, b in _merged([e[1:3] for e in mine.values()]):
        numbered = [f"{n}: {lines[n - 1]}" for n in range(a, b + 1)]
        names = [c[0] for c, e in mine.items() if a <= e[1] and e[2] <= b]
        blocks.append(("\n".join([f"### {key[0]}:{a}-{b}{as_of}"] + numbered), names))
    return blocks


def _merged(spans):
    """Overlapping or touching (first, last) spans as one, in order."""
    runs = []
    for first, last in sorted(spans):
        if runs and first <= runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], max(runs[-1][1], last))
        else:
            runs.append((first, last))
    return runs


def _changes_since(git, args, cap):
    """The diff `git diff ARGS`, ARGS being options, base, -- and paths, with the paths' files not yet added, or
    the command when over the cap; ValueError when git fails."""
    split = args.index("--")
    try:
        diff = git.patch(args[split - 1], args[split + 1:], tuple(args[:split - 1]))
    except RuntimeError as e:
        raise ValueError(str(e)) from e
    return diff.rstrip("\n") if len(diff) <= cap else "over the cap; run: " + " ".join(["git", "diff", *args])
