"""The Helpers, Definitions and Headroom sections of a context pack.

Helpers: each registered helper's name, rules and, when it cites one, its interface lines.
Definitions: the top-level signatures of the Python and Go files in the stage files' directories and in the
modules they import, up to DEFINITIONS_CAP lines. Headroom: each function of the stage's edit files against
the limits. Test files are left out of Definitions and Headroom, as the measurer leaves them out.
Design text: each spec or design section the briefs quote from, whole.
Plan changes: for a docs stage, the paths changed since the plan's start.
render_pack and fit_pack put the sections together into the pack text under its cap.
"""

import ast
import importlib.util
import itertools
import os
import re
import subprocess

_measure_spec = importlib.util.spec_from_file_location("measure", os.path.join(os.path.dirname(__file__), "measure.py"))
measure = importlib.util.module_from_spec(_measure_spec)
_measure_spec.loader.exec_module(measure)

DEFINITIONS_CAP = 300  # signature lines; past it a pack spends its characters on far modules
GO_IMPORTS = re.compile(r'^import\s*(?:\(([^)]*)\)|("[^"]+"))', re.M)
GO_MODULE = re.compile(r"^module\s+(\S+)", re.M)
OMITTED = ["omitted (over the cap)"]
HEADING = re.compile(r"(#{1,6})\s+(.*?)\s*")


def sections(plan_dir, repo, base, files):
    """{helpers, definitions, headroom}: each a list of lines, ["none"] when empty; files are the briefs'."""
    settings = measure.practice_settings.load_settings(repo, plan_dir)
    paths = sorted({f["path"] for f in files if not measure.plan_check.is_test(f["path"])})
    return {"helpers": helper_lines(repo, base, settings["helpers"]) or ["none"],
            "definitions": definition_lines(repo, paths) or ["none"],
            "headroom": headroom_lines(repo, edit_paths(repo, files), {**measure.LIMITS, **settings["limits"]})
            or ["none"]}


def edit_paths(repo, files):
    """The existing, non-test paths of the files whose action is edit, sorted; files are the briefs'."""
    return sorted({f["path"] for f in files if f["action"] == "edit" and not measure.plan_check.is_test(f["path"])
                   and os.path.isfile(os.path.join(repo, f["path"]))})


def helper_lines(repo, base, helpers):
    return [line for h in helpers for line in [f"- {h['name']}: {h['rules']}"] + interface_lines(repo, base, h)]


def interface_lines(repo, base, helper):
    if "interface" not in helper:
        return []
    where, shows = helper["interface"]["where"], helper["interface"]["shows"]
    # excerpt() raises on a where that is not a path:line citation, so such a where is reported as not found
    cited = measure.plan_check.WHERE.fullmatch(where.strip().strip("`"))
    found = measure.plan_check.excerpt(repo, base, where, shows) if cited else None
    if found is None:
        return [f"  interface `{where}` (shows `{shows}`) not found"]
    path, first, last, lines = found
    return [f"  {path}:{n}: {lines[n - 1]}" for n in range(first, last + 1)]


def definition_lines(repo, paths):
    sources = sorted({p for d in {os.path.dirname(p) for p in paths} for p in listed(repo, d)}
                     | {m for p in paths for m in imported(repo, p)})
    lines = [line for p in sources for line in signatures(repo, p)]
    more = [f"- {len(lines) - DEFINITIONS_CAP} more left out"] if len(lines) > DEFINITIONS_CAP else []
    return lines[:DEFINITIONS_CAP] + more


def listed(repo, directory):
    """The Python and Go files of a repository directory, less test files."""
    full = os.path.join(repo, directory)
    names = sorted(os.listdir(full)) if os.path.isdir(full) else []
    return [os.path.join(directory, n) for n in names
            if n.endswith((".py", ".go")) and not measure.plan_check.is_test(os.path.join(directory, n))]


def imported(repo, path):
    """The repository files of the modules a Python or Go file imports."""
    text = read(repo, path)
    if text is None:
        return []
    if path.endswith(".go"):
        candidates = list(itertools.chain.from_iterable(listed(repo, d) for d in go_import_dirs(repo, text)))
    else:
        candidates = [os.path.join(root, m.replace(".", "/") + ".py")
                      for m, root in itertools.product(python_imports(text), (os.path.dirname(path), ""))]
    return [os.path.normpath(c) for c in candidates
            if os.path.isfile(os.path.join(repo, c)) and not measure.plan_check.is_test(c)]


def python_imports(text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    return [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names] + \
        [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module and not n.level]


def go_import_dirs(repo, text):
    # shortcut: only the repository root's go.mod resolves imports; upgrade when a target nests Go modules
    module = GO_MODULE.search(read(repo, "go.mod") or "")
    found = [q for block, one in GO_IMPORTS.findall(text) for q in re.findall(r'"([^"]+)"', block + one)]
    return [q[len(module.group(1)) + 1:] for q in found if module and q.startswith(module.group(1) + "/")]


def signatures(repo, path):
    text = read(repo, path)
    if text is None:
        return []
    if path.endswith(".go"):
        found, _ = measure.go_counts.counts({path: text})
        return [f"- {path}:{f['line']}: {f['signature']}" for f in found.get(path, {}).get("functions", {}).values()]
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    return [f"- {path}:{n.lineno}: {signature(n)}" for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]


def signature(node):
    if isinstance(node, ast.ClassDef):
        bases = ", ".join(ast.unparse(b) for b in node.bases)
        return f"class {node.name}({bases})" if bases else f"class {node.name}"
    returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    keyword = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    return f"{keyword} {node.name}({ast.unparse(node.args)}){returns}"


def counts(repo, paths):
    """{path: counts} of the paths' Python and Go files that parse; the others are left out."""
    python, _ = measure.python_parsed([p for p in paths if p.endswith(".py")],
                                      lambda p: measure.read_text(os.path.join(repo, p)))
    texts = {p: read(repo, p) for p in paths if p.endswith(".go")}
    go, _ = measure.go_counts.counts({p: t for p, t in texts.items() if t})
    return {**python, **go}


def headroom_lines(repo, paths, limits):
    return [line for p, c in sorted(counts(repo, paths).items()) for line in
            [f"- {p}: file_lines {c['lines']}/{limits['file_lines']}"]
            + [f"- {p}:{f['line']} {q}: " + ", ".join(f"{m} {f[m]}/{limits[m]}" for m in measure.METRICS)
               for q, f in c["functions"].items()]]


def read(repo, path):
    """The file's text, or None when it is missing or does not decode."""
    try:
        return measure.read_text(os.path.join(repo, path))
    except (OSError, ValueError):
        return None


def design_sections(repo, docs, quoted):
    """([(text, [name])] of each quoted section found, [names not found]); a name is `<doc>: <section>`."""
    texts = {d["doc"]: read(repo, docs[d["doc"]]) if d["doc"] in docs else None for d in quoted}
    found = {f"{d['doc']}: {d['section']}": section_text(texts[d["doc"]] or "", d["section"]) for d in quoted}
    return ([(f"### {n}\n{t}", [n]) for n, t in found.items() if t is not None],
            [n for n, t in found.items() if t is None])


def plan_changes(repo, phases, briefs):
    """For docs briefs, the paths changed from the first phase's start commit to the working tree, sorted; else [];
    ValueError when git fails."""
    start = phases[0][1].get("record", {}).get("start_commit")
    if not start or not any(b.get("kind") == "docs" for b in briefs):
        return []
    try:
        runs = [measure.git(repo, *args) for args in (["diff", "--name-only", "-z", start],
                                                       ["ls-files", "--others", "--exclude-standard", "-z"])]
    except subprocess.CalledProcessError as e:
        raise ValueError(f"git diff {start}: {e.stderr.strip()}") from e
    return [f"- {p}" for p in sorted(set("".join(runs).split("\0")) - {""})] or ["none"]


def section_text(text, heading):
    """The lines under that Markdown heading up to the next heading of its level or higher, or None."""
    lines = text.splitlines()
    heads = headings(lines)
    found = [(i, level) for i, level, title in heads if title == heading]
    if not found:
        return None
    start, level = found[0]
    end = next((i for i, n, _ in heads if i > start and n <= level), len(lines))
    return "\n".join(lines[start + 1:end]).strip("\n")


def headings(lines):
    """(index, level, title) of each Markdown heading line; a '#' line inside a code fence is not a heading."""
    fenced = list(itertools.accumulate((t.lstrip().startswith(("```", "~~~")) for t in lines), lambda x, y: x != y))
    return [(i, len(m.group(1)), m.group(2)) for i, t in enumerate(lines) if not fenced[i] and (m := HEADING.fullmatch(t))]


def render_pack(sections, kept, left, definitions):
    """The pack text from its sections: not_found, helpers, headroom, design, changes and plan changes."""
    left_out = [f"- `{w}`" for w in left] or ["none"]
    return "\n".join(["Context pack:", "", "Not found:"] + sections["not_found"] + ["", "Helpers:"] + sections["helpers"]
                     + ["", "Definitions:"] + definitions + ["", "Headroom:"] + sections["headroom"]
                     + ["", "Design text:"] + ([t for t, _ in sections["design"]] or ["none"])
                     + ["", "Excerpts:"] + ([t for t, _ in kept] or ["none"])
                     + [""] + sections["changes"]
                     + (["", "Plan changes:"] + sections["plan_changes"] if sections["plan_changes"] else [])
                     + ["", "Left out (over the cap):"] + left_out) + "\n"


def fit_pack(sections, kept, left, definitions, cap):
    """Leaves the largest design section out, then the largest excerpt, then Definitions, until the pack fits
    (pd.render.pack's order, kept here for the parity tests until the cutover)."""
    text = render_pack(sections, kept, left, definitions)
    if len(text) <= cap or (not kept and not sections["design"] and definitions == OMITTED):
        return text
    if sections["design"]:
        rest, names = without_largest(sections["design"])
        return fit_pack({**sections, "design": rest}, kept, left + names, definitions, cap)
    if kept:
        rest, names = without_largest(kept)
        return fit_pack(sections, rest, left + names, definitions, cap)
    return fit_pack(sections, kept, left, OMITTED, cap)


def without_largest(blocks):
    """The (text, names) blocks less the one with the longest text, and that one's names."""
    largest = max(blocks, key=lambda k: len(k[0]))
    return [k for k in blocks if k is not largest], largest[1]
