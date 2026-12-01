#!/usr/bin/env python3
"""Measure a change's code against the practice limits.

Usage:
  measure.py --repo DIR --base COMMIT [--stage PHASE_DIR NN.n] [PATH...]

Prints one JSON object {findings, not_measured}: the findings of the PATHs'
change from COMMIT to the working tree. --stage measures that stage brief's
files instead, less the phase's preexisting paths and the plan directory,
with the brief's allow, the paths of the existing contracts it uses and the
plan directory's build.json as settings. Exit 1 on a high finding, else 0.

A finding: {kind, file, line, name, metric, value, limit, level, edited,
detail}. kind is limit, growth, split, dense, boundary, duplicate, orphan,
unreferenced, residue, forbidden or candidate; level low, medium or high;
edited whether the code existed at the base.
"""

import argparse
import ast
import collections
import difflib
import io
import itertools
import json
import keyword
import os
import re
import subprocess
import sys
import textwrap
import tokenize

# plan-check.py's TESTY, copied: build-check's test stub execs this file away from plan-check.py
TESTY = re.compile(r"(^|/)tests?/|(^|/)test_|\.test\.|::test_")
TEST_ENDINGS = ("_test.go", "_test.py", "conftest.py")
LIMITS = {"statements": 25, "nesting": 3, "branches": 8, "params": 5, "file_lines": 500}
METRICS = ("statements", "nesting", "branches", "params")
LEVELS = ["low", "medium", "high"]
NESTS = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.TryStar, ast.Match)
BRANCHES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.match_case)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
EXITS = (ast.Return, ast.Raise, ast.Continue, ast.Break)
RESIDUE_NAME = re.compile(r"(^|_)(old|legacy|deprecated|v\d+)(_|$)", re.I)
CHANGE_NOTE = re.compile(r"\b(previously|used to|no longer|now uses)\b", re.I)
RESIDUE_LEVELS = {"unused_local": "high", "unreachable": "high", "change_comment": "low"}
DUPLICATE = 6
TOKEN = re.compile(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|\$?[A-Za-z_]\w*|\d[\w.]*|\S")
IMPORT_LINE = re.compile(r"\s*(from\s+\S+\s+)?import\s")
BRACKETS = set("()[]{},;: ")


def measure(top, base, paths, settings, scope):
    """{findings, not_measured} of the paths' change from base to the working tree under top.

    settings is build.json's object; scope is {allow: the brief's allow list, contract_paths: [path]}.
    """
    kept = [p for p in paths if not is_test(p)]
    python = [p for p in kept if p.endswith(".py")]
    at_base = set(git(top, "ls-tree", "-r", "-z", "--name-only", base, "--", *kept).split("\0")) if kept else set()
    olds = {p: python_counts(git(top, "show", f"{base}:{p}")) for p in python if p in at_base}
    news = {p: python_counts(read_text(os.path.join(top, p))) for p in python if os.path.isfile(os.path.join(top, p))}
    listed = [p for p in git(top, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
              if p and not is_test(p)]
    exempt = set(scope["contract_paths"]) | {h["interface"]["where"].split(":")[0] for h in settings.get("helpers", [])}
    findings = (python_findings(olds, news) + reference_findings(top, olds, news) + residue_findings(top, olds, news)
                + boundary_findings(top, olds, news, paths, exempt) + duplicate_findings(top, base, kept, at_base, listed)
                + candidate_findings(top, listed, olds, news))
    return {"findings": [f for f in findings if not allowed(f, scope["allow"])],
            "not_measured": [p for p in kept if not p.endswith(".py") and os.path.isfile(os.path.join(top, p))]}


def is_test(path):
    return TESTY.search(path) is not None or path.endswith(TEST_ENDINGS)


def git(top, *args):
    return subprocess.run(["git", "-C", top, *args], capture_output=True, text=True, check=True).stdout


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def python_counts(text):
    """{functions: {qualname: counts}, names: bindings, refs: Counter of referenced names, lines, residue,
    calls} of a Python source."""
    tree = ast.parse(text)
    names = bindings(tree)
    return {"functions": {q: function_counts(f) for q, f in defs(tree.body, "") if not isinstance(f, ast.ClassDef)},
            "names": names, "residue": residue(tree, text, names), "boundary": boundary(tree),
            "calls": [call_shape(n) for n in ast.walk(tree) if isinstance(n, ast.Call)],
            "refs": collections.Counter(n.id if isinstance(n, ast.Name) else n.attr for n in ast.walk(tree)
                                        if isinstance(n, (ast.Name, ast.Attribute))),
            "lines": len(text.splitlines())}


def defs(nodes, prefix):
    """(qualname, node) of the module's and classes' classes and functions; a nested function belongs to its
    parent."""
    for n in nodes:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield prefix + n.name, n
        if isinstance(n, ast.ClassDef):
            yield from defs(n.body, f"{prefix}{n.name}.")


def bindings(tree):
    """{qualname: {name, line, local, exempt}} of the source's imports and its module's and classes' classes and
    functions; local when only references in this file count, exempt when no unreferenced finding names it."""
    imported = itertools.chain.from_iterable(
        ((a.asname or a.name.split(".")[0], n) for a in n.names if a.name != "*")
        for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)))
    imports = {name: {"name": name, "line": n.lineno, "local": True,
                      "exempt": getattr(n, "module", None) == "__future__"} for name, n in imported}
    return {**imports, **{q: {"name": n.name, "line": n.lineno, "local": "." not in q and n.name.startswith("_"),
                              "exempt": bool(n.decorator_list) or n.name == "main"
                              or (n.name.startswith("__") and n.name.endswith("__"))}
                          for q, n in defs(tree.body, "")}}


def function_counts(f):
    body = f.body[1:] if ast.get_docstring(f) is not None else f.body
    module = ast.Module(body=body, type_ignores=[])
    nodes = list(ast.walk(module))[1:]
    a = f.args
    params = [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg] if x]
    dense = ([("nested_conditional", n.lineno) for n in nodes
              if isinstance(n, ast.IfExp) and sum(isinstance(m, ast.IfExp) for m in ast.walk(n)) > 1]
             + [("comprehension_fors", n.lineno) for n in nodes
                if isinstance(n, COMPREHENSIONS) and len(n.generators) > 1])
    return {"line": f.lineno, "body": ast.dump(module),
            "statements": sum(isinstance(n, ast.stmt) for n in nodes),
            "nesting": block_depth(body, 0),
            "branches": sum(isinstance(n, BRANCHES) for n in nodes),
            "params": len(params) - (params[:1] in (["self"], ["cls"])),
            "kwargs": a.kwarg is not None, "dense": dense, "defaults": default_params(f)}


def default_params(f):
    """{name: index among a call's positional arguments, None for keyword-only} of f's defaulted parameters."""
    a = f.args
    positional = a.posonlyargs + a.args
    first = len(positional) - len(a.defaults)
    skip = [x.arg for x in positional[:1]] in (["self"], ["cls"])
    return {**{x.arg: i - skip for i, x in enumerate(positional) if i >= first},
            **{x.arg: None for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None}}


def call_shape(call):
    """(callee name, positional count, keyword names) of a call; a starred argument passes every position, a
    ** argument (keyword None) every keyword."""
    f = call.func
    count = float("inf") if any(isinstance(x, ast.Starred) for x in call.args) else len(call.args)
    return f.id if isinstance(f, ast.Name) else getattr(f, "attr", ""), count, {k.arg for k in call.keywords}


def residue(tree, text, names):
    """(rule, qualname, detail, line) of the source's residue; the first three identify it apart from its line.
    names are the source's bindings."""
    functions = [(q, f) for q, f in defs(tree.body, "") if not isinstance(f, ast.ClassDef)]
    aliases = [("alias", n.targets[0].id, "", n.lineno) for n in tree.body
               if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
               and isinstance(n.value, ast.Name) and n.value.id in names]
    old_names = [("old_name", q, "", n.lineno) for q, n in defs(tree.body, "") if RESIDUE_NAME.search(n.name)]
    return (list(itertools.chain.from_iterable(function_residue(q, f) for q, f in functions))
            + comment_residue(text, functions) + aliases + old_names)


def boundary(tree):
    """(rule, qualname, detail, line) of the source's imports, detail the module with a dot per relative level, and
    of its use of another module's `_` names by import or as an attribute of an imported name, detail module.name."""
    functions = [(q, f) for q, f in defs(tree.body, "") if not isinstance(f, ast.ClassDef)]
    nodes = list(ast.walk(tree))
    imports = [n for n in nodes if isinstance(n, (ast.Import, ast.ImportFrom))]
    bound = set(itertools.chain.from_iterable((a.asname or a.name.split(".")[0] for a in n.names) for n in imports))
    modules = itertools.chain.from_iterable(
        [("import", a.name, n) for a in n.names] if isinstance(n, ast.Import)
        else [("import", "." * n.level + (n.module or ""), n)] for n in imports)
    names = itertools.chain.from_iterable(
        (("private_import", f"{'.' * n.level}{n.module or ''}.{a.name}", n) for a in n.names if is_private(a.name))
        for n in imports if isinstance(n, ast.ImportFrom))
    attributes = [("private_attribute", f"{n.value.id}.{n.attr}", n) for n in nodes
                  if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in bound
                  and is_private(n.attr)]
    return [(rule, scope_of(functions, n.lineno), detail, n.lineno)
            for rule, detail, n in itertools.chain(modules, names, attributes)]


def is_private(name):
    return name.startswith("_") and not name.endswith("__")


def function_residue(qual, f):
    """Residue items of one function, its nested functions included; an unused parameter only of a module-level
    undecorated function."""
    nodes = list(ast.walk(f))
    loaded = {n.id for n in nodes if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Store)}
    declared = set(itertools.chain.from_iterable(n.names for n in nodes if isinstance(n, (ast.Global, ast.Nonlocal))))
    stored = {t.id: t.lineno for t in sorted(assigned(nodes), key=lambda t: t.lineno, reverse=True)}
    a = f.args
    params = [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg] if x]
    plain = "." not in qual and not f.decorator_list
    return ([("unused_local", qual, name, line) for name, line in stored.items()
             if name not in loaded | declared and not name.startswith("_")]
            + [("unreachable", qual, ast.dump(s), s.lineno) for s in unreachable(nodes)]
            + [("unused_default", qual, p, f.lineno) for p in default_params(f)]
            + [("unused_param", qual, p, f.lineno) for p in params if plain and p not in loaded and p[0] != "_"]
            + ([("forwarding", qual, "", f.lineno)] if not f.decorator_list and forwards(f, params) else []))


def assigned(nodes):
    """The Name targets of the nodes' assignments; a tuple's names and an except's name are not among them."""
    targets = itertools.chain.from_iterable(
        n.targets if isinstance(n, ast.Assign) else [n.target] for n in nodes
        if isinstance(n, (ast.Assign, ast.NamedExpr)) or (isinstance(n, ast.AnnAssign) and n.value is not None))
    return [t for t in targets if isinstance(t, ast.Name)]


def unreachable(nodes):
    """The first statement after a return, raise, continue or break in each of the nodes' blocks, and each
    `if False:`."""
    blocks = itertools.chain.from_iterable(
        [getattr(n, field, None) for field in ("body", "orelse", "finalbody")] for n in nodes)
    after = [next((b[i] for i in range(1, len(b)) if isinstance(b[i - 1], EXITS)), None)
             for b in blocks if isinstance(b, list)]
    never = [n for n in nodes if isinstance(n, ast.If) and isinstance(n.test, ast.Constant) and n.test.value is False]
    return [s for s in after if s] + never


def forwards(f, params):
    """Whether f's whole body passes its parameters, and only them, to one call."""
    body = f.body[1:] if ast.get_docstring(f) is not None else f.body
    if len(body) != 1 or not isinstance(body[0], (ast.Return, ast.Expr)) or not isinstance(body[0].value, ast.Call):
        return False
    call = body[0].value
    passed = [x.value if isinstance(x, ast.Starred) else x for x in call.args] + [k.value for k in call.keywords]
    return all(isinstance(x, ast.Name) for x in passed) and sorted(x.id for x in passed) == sorted(params)


def comment_residue(text, functions):
    """Commented-out code, the first of two consecutive comment lines that together parse to a call or an
    assignment in each run, and change notes; functions are the source's (qualname, node)."""
    comments = [(t.start[0], t.string, t.line.lstrip().startswith("#"))
                for t in tokenize.generate_tokens(io.StringIO(text).readline) if t.type == tokenize.COMMENT]
    alone = {line: string for line, string, whole in comments if whole}
    code = {line for line in alone if line + 1 in alone and is_code([alone[line], alone[line + 1]])}
    return ([("commented_code", scope_of(functions, line), alone[line] + alone[line + 1], line)
             for line in sorted(code) if line - 1 not in code]
            + [("change_comment", scope_of(functions, line), string, line)
               for line, string, _ in comments if CHANGE_NOTE.search(string)])


def is_code(comments):
    """Whether the comments, '#' removed and dedented, parse to a call or an assignment."""
    try:
        tree = ast.parse(textwrap.dedent("\n".join(c[1:] for c in comments)))
    except SyntaxError:
        return False
    return any(isinstance(n, (ast.Call, ast.Assign, ast.AugAssign))
               or (isinstance(n, ast.AnnAssign) and n.value is not None) for n in ast.walk(tree))


def scope_of(functions, line):
    """The qualname of the function holding line, "" outside every function."""
    return next((q for q, f in functions if f.lineno <= line <= f.end_lineno), "")


def block_depth(stmts, depth):
    return max((stmt_depth(s, depth) for s in stmts), default=depth)


def stmt_depth(s, depth):
    """The deepest block under s; with, def and class add no level, an elif none beyond its if."""
    inner = depth + 1 if isinstance(s, NESTS) else depth
    if isinstance(s, ast.If) and len(s.orelse) == 1 and isinstance(s.orelse[0], ast.If):
        return max(block_depth(s.body, inner), stmt_depth(s.orelse[0], depth))
    blocks = ([getattr(s, f, []) for f in ("body", "orelse", "finalbody")]
              + [h.body for h in getattr(s, "handlers", [])] + [c.body for c in getattr(s, "cases", [])])
    return max([depth] + [block_depth(b, inner) for b in blocks if b])


def places(files):
    """{(path, qualname): counts} of every function in files {path: python_counts}."""
    return dict(itertools.chain.from_iterable(
        (((path, q), c) for q, c in counts["functions"].items()) for path, counts in files.items()))


def python_findings(olds, news):
    """Findings of the change from olds to news, {path: python_counts}; a function whose body matches a
    removed function's body is moved, and measured as an edit of it."""
    was_at, now_at = places(olds), places(news)
    moved = {c["body"]: c for k, c in was_at.items() if k not in now_at}
    functions = [function_findings(p, q, c, was_at.get((p, q)) or moved.get(c["body"]), news[p]["refs"])
                 for (p, q), c in now_at.items()]
    files = [size_finding({"file": p, "line": 1, "name": "", "edited": p in olds}, "file_lines",
                          news[p]["lines"], olds[p]["lines"] if p in olds else None) for p in news]
    return list(itertools.chain.from_iterable(functions)) + [f for f in files if f]


def function_findings(path, qual, now, was, refs):
    site = {"file": path, "line": now["line"], "name": qual, "edited": was is not None}
    sizes = [size_finding(site, m, now[m], was and was[m]) for m in METRICS]
    changed = was is None or was["body"] != now["body"]
    dense = [rule_finding("dense", {**site, "line": line}, rule) for rule, line in now["dense"]] if changed else []
    split = [rule_finding("split", site, rule) for rule in split_rules(qual, now, refs)] if was is None else []
    return [f for f in sizes if f] + dense + split


def split_rules(qual, now, refs):
    """The split rules a new private function with one call site breaks."""
    name = qual.rsplit(".", 1)[-1]
    if not name.startswith("_") or name.endswith("__") or refs[name] != 1:
        return []
    return [rule for rule, hit in (("private_params", now["params"] >= 4), ("private_kwargs", now["kwargs"]),
                                   ("numbered_name", re.search(r"\d$", name) is not None)) if hit]


def reference_findings(top, olds, news):
    """Orphan (high) of a definition whose non-test references the change took from some to none, unreferenced
    (low) of a new one with none; olds and news are {path: python_counts}."""
    added = set(itertools.chain.from_iterable(
        ((p, q) for q in c["names"] if p not in olds or q not in olds[p]["names"]) for p, c in news.items()))
    dropped = set().union(*(c["refs"] - news.get(p, {"refs": collections.Counter()})["refs"] for p, c in olds.items()))
    now_files = {**mentioning(top, dropped | {news[p]["names"][q]["name"] for p, q in added}), **news}
    base_files = {**{p: c for p, c in now_files.items() if p not in news}, **olds}
    totals = [sum((c["refs"] for c in files.values()), collections.Counter()) for files in (base_files, now_files)]
    sites = itertools.chain.from_iterable(
        ((p, q, d) for q, d in c["names"].items() if d["name"] in dropped or (p, q) in added)
        for p, c in now_files.items())
    findings = [reference_finding({"file": p, "line": d["line"], "name": q, "edited": (p, q) not in added}, d,
                                  [base_files.get(p, {"refs": collections.Counter()})["refs"],
                                   now_files[p]["refs"]] if d["local"] else totals)
                for p, q, d in sites]
    return [f for f in findings if f]


def residue_findings(top, olds, news):
    """Residue of the items news hold and no file of olds holds, {path: python_counts}; a default parameter only
    when no call in the working tree passes it."""
    was = {r[:3] for r in itertools.chain.from_iterable(c["residue"] for c in olds.values())}
    added = list(itertools.chain.from_iterable(
        ((p, r) for r in c["residue"] if r[:3] not in was) for p, c in news.items()))
    defaulted = {r[1].rsplit(".", 1)[-1] for _, r in added if r[0] == "unused_default"}
    calls = list(itertools.chain.from_iterable(c["calls"] for c in {**mentioning(top, defaulted), **news}.values()))
    kept = [(p, r) for p, r in added if r[0] != "unused_default"
            or not passed(calls, r[1], r[2], news[p]["functions"][r[1]]["defaults"][r[2]])]
    return [{**rule_finding("residue", {"file": p, "line": r[3], "name": r[1],
                                        "edited": p in olds and (not r[1] or r[1] in olds[p]["names"])}, r[0]),
             "level": RESIDUE_LEVELS.get(r[0], "medium")} for p, r in kept]


def boundary_findings(top, olds, news, paths, exempt):
    """Boundary findings of the items a file of news holds and the same file of olds does not, {path:
    python_counts}: another module's `_` name (high), the first import of a module that is not standard library and
    has no file in the paths' directories or among the exempt files (medium)."""
    was = {p: {(r[0], r[2]) for r in c["boundary"]} for p, c in olds.items()}
    added = itertools.chain.from_iterable(
        ((p, r) for r in c["boundary"] if (r[0], r[2]) not in was.get(p, set())) for p, c in news.items())
    first = {(p, r[0], r[2]): (p, r) for p, r in reversed(list(added))}
    imports = [(p, r) for p, r in first.values() if r[0] == "import"
               and (r[2].startswith(".") or r[2].split(".")[0] not in sys.stdlib_module_names)]
    listed = git(top, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.py") if imports else ""
    files = listed.split("\0")
    dirs = {os.path.dirname(p) for p in paths}
    outside = [(p, ("outside_import", *r[1:])) for p, r in imports
               if not any(os.path.dirname(f) in dirs or f in exempt for f in module_files(p, r[2], files))]
    private = [(p, r) for p, r in first.values() if r[0] != "import"]
    return [{**rule_finding("boundary", {"file": p, "line": r[3], "name": r[1],
                                         "edited": p in olds and (not r[1] or r[1] in olds[p]["names"])}, r[0]),
             "level": "medium" if r[0] == "outside_import" else "high", "detail": r[2]} for p, r in outside + private]


def module_files(path, module, files):
    """The files module, imported in path, may be: rooted at path's package when relative, else at any directory."""
    name = module.lstrip(".")
    level = len(module) - len(name)
    parts = [os.path.dirname(path), *[".."] * (level - 1)] if level else []
    stem = os.path.normpath(os.path.join(*parts, name.replace(".", "/")))
    # shortcut: a namespace package (no __init__.py) does not resolve and reads as outside; resolve its submodules
    # when a measured repository imports from one
    shapes = (os.path.normpath(stem + ".py"), os.path.normpath(stem + "/__init__.py"))
    if level:
        return [f for f in files if f in shapes]
    return [f for f in files if ("/" + f).endswith(tuple("/" + s for s in shapes))]


def duplicate_findings(top, base, paths, at_base, listed):
    """Duplicate findings of the paths' runs of 6 or more added significant lines whose normalized text matches
    another place in the listed files: low up to 9 lines, medium from 10."""
    texts = {p: t for p, t in ((p, text_of(os.path.join(top, p))) for p in listed) if t is not None}
    lines = {p: significant_lines(t) for p, t in texts.items()}
    added = {p: added_lines(git(top, "show", f"{base}:{p}") if p in at_base else "", texts[p])
             for p in paths if p in texts}
    index = collections.defaultdict(list)
    for p, seq in lines.items():
        for i in range(len(seq) - DUPLICATE + 1):
            index[window(seq, i)].append((p, i))
    runs = itertools.chain.from_iterable(((p, *r) for r in duplicate_runs(p, added, lines, index)) for p in added)
    return [{"kind": "duplicate", "file": p, "line": lines[p][i][0], "name": "", "edited": p in at_base,
             "metric": "duplicate_lines", "value": n, "limit": DUPLICATE, "level": "low" if n < 10 else "medium",
             "detail": f"same as {mp}:{lines[mp][mi][0]}"} for p, i, n, (mp, mi) in runs]


def text_of(path):
    """The file's text; None when it is no file, holds a NUL byte or is not UTF-8."""
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        data = f.read()
    try:
        return None if b"\0" in data else data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def significant_lines(text):
    """(line number, normalized text) of the text's lines holding more than brackets, separators and blanks, imports
    left out."""
    shaped = ((n, normalized(line)) for n, line in enumerate(text.splitlines(), 1) if not IMPORT_LINE.match(line))
    return [(n, s) for n, s in shaped if set(s) - BRACKETS]


def normalized(line):
    """The line's tokens joined by spaces, each literal as L and each name but a keyword, a called name or an
    attribute as _."""
    tokens = TOKEN.findall(line)
    return " ".join(token_shape(tokens, k) for k in range(len(tokens)))


def token_shape(tokens, k):
    t = tokens[k]
    if t[0] in "\"'" or t[0].isdigit():
        return "L"
    if not (t[0].isalpha() or t[0] in "_$") or keyword.iskeyword(t):
        return t
    called = tokens[k + 1:k + 2] == ["("]
    attribute = tokens[k - 1:k] == ["."] or tokens[max(k - 2, 0):k] == ["-", ">"]
    return t if called or attribute else "_"


def added_lines(old, new):
    """The line numbers of new's lines that no line of old matches."""
    ops = difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False).get_opcodes()
    return set(itertools.chain.from_iterable(range(j1 + 1, j2 + 1) for tag, _, _, j1, j2 in ops if tag != "equal"))


def window(seq, i):
    return tuple(s for _, s in seq[i:i + DUPLICATE])


def duplicate_runs(path, added, lines, index):
    """(start, length, (path, start)) of path's longest runs of added significant lines matching another place, first
    lines first; an added place after the run is left to report it."""
    seq = lines[path]
    is_added = [n in added[path] for n, _ in seq]
    found, i = [], 0
    while i <= len(seq) - DUPLICATE:
        fresh = all(is_added[i:i + DUPLICATE])
        matches = [m for m in index[window(seq, i)] if other_place(path, i, m, added, lines)] if fresh else []
        best = max(((match_length(path, i, m, lines, is_added), m) for m in matches), default=None)
        found = found + [(i, *best)] if best else found
        i += best[0] if best else 1
    return found


def other_place(path, i, place, added, lines):
    """Whether place, a (path, start) of the window at path's start i, lies 6 or more lines apart from it and is no
    added run after it."""
    mp, mi = place
    if mp == path and abs(mi - i) < DUPLICATE:
        return False
    return not (place > (path, i) and lines[mp][mi][0] in added.get(mp, ()))


def match_length(path, i, place, lines, is_added):
    """How many significant lines from path's start i on are added and equal place's, the two copies kept apart."""
    mp, mi = place
    mine = lines[path][:mi] if mp == path and mi > i else lines[path]
    theirs = lines[mp][:i] if mp == path and mi < i else lines[mp]
    return next(n for n in itertools.count(DUPLICATE) if i + n >= len(mine) or mi + n >= len(theirs)
                or not is_added[i + n] or mine[i + n][1] != theirs[mi + n][1])


def candidate_findings(top, listed, olds, news):
    """Candidates (low) naming, for each new function but a dunder, each function of its directory's listed Python
    files at base with the same last name word and parameter count."""
    was_at, now_at = places(olds), places(news)
    bodies = {c["body"] for c in was_at.values()}
    new = [(p, q, c) for (p, q), c in now_at.items()
           if (p, q) not in was_at and c["body"] not in bodies and not q.endswith("__")]
    dirs = {os.path.dirname(p) for p, _, _ in new}
    others = {p: python_counts(read_text(os.path.join(top, p))) for p in listed if p.endswith(".py")
              and p not in news and os.path.dirname(p) in dirs and os.path.isfile(os.path.join(top, p))}
    pairs = itertools.product(new, places({**others, **olds}).items())
    return [{**rule_finding("candidate", {"file": p, "line": c["line"], "name": q, "edited": False}, "candidate"),
             "level": "low", "detail": f"{ep}:{eq}"} for (p, q, c), ((ep, eq), e) in pairs
            if os.path.dirname(ep) == os.path.dirname(p) and last_word(eq) == last_word(q) and e["params"] == c["params"]]


def last_word(qual):
    return qual.rsplit(".", 1)[-1].strip("_").rsplit("_", 1)[-1].lower()


def passed(calls, qual, param, index):
    """Whether a call of the function passes param, by keyword or, when index is not None, by position."""
    name = qual.rsplit(".", 1)[-1]
    return any(callee == name and (param in keys or None in keys or (index is not None and count > index))
               for callee, count, keys in calls)


def mentioning(top, names):
    """{path: python_counts} of the working tree's non-test Python files holding any of names as a word."""
    if not names:
        return {}
    run = subprocess.run(["git", "-C", top, "grep", "--untracked", "-lzwFf", "-", "--", "*.py"],
                         input="\n".join(names), capture_output=True, text=True)
    if run.returncode > 1:  # 1 is no match
        raise subprocess.CalledProcessError(run.returncode, run.args, run.stdout, run.stderr)
    return {p: python_counts(read_text(os.path.join(top, p))) for p in run.stdout.split("\0") if p and not is_test(p)}


def reference_finding(site, binding, refs):
    """refs is the [base, now] Counter of references that count for the binding."""
    was, now = (r[binding["name"]] for r in refs)
    if now or (not was and (site["edited"] or binding["exempt"])):
        return None
    orphan = was > 0
    return {"kind": "orphan" if orphan else "unreferenced", **site, "metric": "references", "value": 0, "limit": 1,
            "level": "high" if orphan else "low", "detail": f"was {was}" if orphan else ""}


def size_finding(site, metric, value, was):
    """A limit finding, or growth when an over-limit value at base grew; None within the limit or not grown."""
    limit = LIMITS[metric]
    if value <= limit or (was is not None and was > limit and value <= was):
        return None
    level = level_of(value / limit)
    grown = was is not None and was > limit
    return {"kind": "growth" if grown else "limit", **site, "metric": metric, "value": value, "limit": limit,
            "level": LEVELS[min(LEVELS.index(level) + 1, 2)] if grown else level,
            "detail": f"was {was}" if grown else ""}


def level_of(ratio):
    if ratio <= 1.25:
        return "low"
    return "medium" if ratio <= 1.5 else "high"


def rule_finding(kind, site, rule):
    return {"kind": kind, **site, "metric": rule, "value": 1, "limit": 0, "level": "medium", "detail": ""}


def allowed(finding, allow):
    """Whether a brief allow entry covers the finding's metric up to its value."""
    where = f"{finding['file']}:{finding['name']}" if finding["name"] else finding["file"]
    return any(a["where"] == where and a["metric"] == finding["metric"] and finding["value"] <= a["value"]
               for a in allow)


def is_high(result):
    return any(f["level"] == "high" for f in result["findings"])


def plan_settings(plan_dir):
    """The plan directory's build.json object, {} without one."""
    path = os.path.join(plan_dir, "build.json")
    if not os.path.isfile(path):
        return {}
    with open(path) as f:
        return json.load(f)


def stage_scope(brief, existing):
    """The brief's allow and the file part of each plan.json existing contract its uses name."""
    used = set(brief["uses"])
    return {"allow": brief.get("allow", []),
            "contract_paths": sorted({e["path"].split(":")[0] for e in existing if e["name"] in used})}


def measure_stage(top, base, plan_dir, preexisting, brief, existing):
    """measure() of the stage's brief files, less the preexisting paths and the plan directory's."""
    plan_rel = os.path.relpath(os.path.realpath(plan_dir), top)
    paths = [f["path"] for f in brief["files"]
             if f["path"] not in preexisting and not (f["path"] + "/").startswith(plan_rel + "/")]
    return measure(top, base, paths, plan_settings(plan_dir), stage_scope(brief, existing))


def read_json(path):
    with open(path) as f:
        return json.load(f)


def main(argv):
    p = argparse.ArgumentParser(prog="measure.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--stage", nargs=2, metavar=("PHASE_DIR", "NN.n"))
    p.add_argument("paths", nargs="*")
    a = p.parse_args(argv)
    top = subprocess.run(["git", "-C", a.repo, "rev-parse", "--show-toplevel"], capture_output=True,
                         text=True, check=True).stdout.strip()
    if a.stage:
        pdir = os.path.realpath(a.stage[0])
        plan_dir = os.path.dirname(pdir)
        preexisting = read_json(os.path.join(pdir, "phase.json"))["record"].get("preexisting", [])
        brief = read_json(os.path.join(pdir, f"{a.stage[1]}.json"))["brief"]
        existing = read_json(os.path.join(plan_dir, "plan.json"))["existing"]
        result = measure_stage(top, a.base, plan_dir, preexisting, brief, existing)
    else:
        result = measure(top, a.base, a.paths, {}, {"allow": [], "contract_paths": []})
    print(json.dumps(result))
    return 1 if is_high(result) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
