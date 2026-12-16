"""Measure a change's code against the practice limits.

measure() gives the findings of a change from a base commit to the working tree; measure_stage() those of a
stage brief's files, less the phase's preexisting paths and the plan directory, with the brief's allow, the paths
of the existing contracts it uses and the plan directory's build.json merged into the repository's
.phased-delivery/helpers.json as settings.

A finding: {kind, file, line, name, metric, value, limit, level, edited,
detail}. kind is limit, growth, split, dense, boundary, duplicate, orphan,
unreferenced, residue, forbidden or candidate; level low, medium or high;
edited whether the code existed at the base.
"""

import ast
import collections
import fnmatch
import itertools
import os
import re
import subprocess
import sys

from pd.data.files import load_json
from pd.data.plan import STAGE_FILE, is_test
from pd.data.settings import load_settings

from . import go_counts, lint, python_items, text
from .named_tests import changed_tests as changed_tests
from .named_tests import removed_tests as removed_tests
from .named_tests import test_assertions as test_assertions

LIMITS = {"statements": 25, "nesting": 3, "branches": 10, "params": 5, "returns": 4, "file_lines": 500}
METRICS = ("statements", "nesting", "branches", "params", "returns")
BODY_METRICS = ("statements", "nesting", "branches")  # a module or class body is measured for these alone
# the rules of new code beside the limits; the builder's and the structure reviewer's guides name each (test_guides)
DENSE_RULES = ("nested_conditional", "comprehension_fors", "flatten_fors")
SPLIT_RULES = ("private_params", "private_kwargs", "numbered_name", "private_returns")
SPLIT_PARAMS = 4  # a new private function with one caller takes fewer parameters than this
SPLIT_RETURNS = 3  # and hands back fewer values than this
LEVELS = ["low", "medium", "high"]
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
NESTS = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.TryStar, ast.Match)
BRANCHES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.match_case)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
RESIDUE_LEVELS = {"unused_local": "high", "unreachable": "high", "change_comment": "low"}
SCAFFOLD_KINDS = ("skeleton", "interfaces", "skeleton+interfaces")
SCAFFOLD_FINDINGS = {("unreferenced", "references"), ("residue", "unused_param"),
                     ("residue", "unused_default")}


def measure(top, base, paths, settings, scope):
    """{findings, not_measured} of the paths' change from base to the working tree under top.

    settings is load_settings()'s object; scope is {allow: the brief's allow list, contract_paths: [path], and
    optionally provided: [name] of functions and classes the stage provides, never reported unreferenced}.
    """
    kept = [p for p in paths if not is_test(p)]
    python = [p for p in kept if p.endswith(".py")]
    at_base = set(git(top, "ls-tree", "-r", "-z", "--name-only", base, "--", *kept).split("\0")) if kept else set()
    go = [p for p in kept if p.endswith(".go")]
    go_news, unparsed = go_counts.counts({p: read_text(os.path.join(top, p)) for p in go
                                          if os.path.isfile(os.path.join(top, p))})
    go_olds = go_counts.counts({p: git(top, "show", f"{base}:{p}") for p in go if p in at_base and p not in unparsed})[0]
    py_news, py_unparsed = python_parsed([p for p in python if os.path.isfile(os.path.join(top, p))],
                                         lambda p: read_text(os.path.join(top, p)))
    olds = {**go_olds, **python_parsed([p for p in python if p in at_base and p not in py_unparsed],
                                       lambda p: git(top, "show", f"{base}:{p}"))[0]}
    news = {**go_news, **py_news}
    listed = [p for p in git(top, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
              if p and not is_test(p) and not any(fnmatch.fnmatch(p, g) for g in settings.get("reference", []))]
    exempt = set(scope["contract_paths"]) | {h["interface"]["where"].split(":")[0] for h in settings["helpers"]
                                                  if "interface" in h}
    base_text = lambda p: git(top, "show", f"{base}:{p}") if p in at_base else None
    findings = (python_findings(olds, news, {**LIMITS, **settings["limits"]}) + reference_findings(top, olds, news)
                + residue_findings(top, olds, news) + boundary_findings(top, olds, news, paths, exempt)
                + text.duplicate_findings(top, kept, listed, base_text)
                + candidate_findings(top, listed, olds, news))
    # forbid is never allowed: only a helper's interface or exempt glob removes it.
    provided = set(scope.get("provided", []))
    findings = [f for f in findings if not (f["kind"] == "unreferenced" and f["name"].rsplit(".", 1)[-1] in provided)]
    others = [p for p in kept if not p.endswith((".py", ".go")) and os.path.isfile(os.path.join(top, p))]
    linted = lint.lint_findings(top, others, settings.get("linters", []), base_text)
    return {"findings": [f for f in findings if not allowed(f, scope["allow"])]
            + text.forbidden_findings(top, kept, settings["helpers"], base_text) + linted["findings"],
            # a path with a lint reason is listed once, with the reason
            "not_measured": [p for p in others if p not in linted["covered"]
                             and not any(r.startswith(f"{p}: ") for r in linted["reasons"])]
            + [f"{p}: {why}" for p, why in {**unparsed, **py_unparsed}.items()] + linted["reasons"]}


def git(top, *args):
    return subprocess.run(["git", "-C", top, *args], capture_output=True, text=True, check=True).stdout


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def python_parsed(paths, read):
    """({path: python_counts}, {path: reason}) of read(path) for each path; a text that does not decode or parse
    has a reason instead of counts."""
    results = {p: parse_python(read, p) for p in paths}
    return ({p: r for p, r in results.items() if isinstance(r, dict)},
            {p: r for p, r in results.items() if isinstance(r, str)})


def parse_python(read, path):
    try:
        return python_counts(read(path))
    except (SyntaxError, ValueError) as e:  # UnicodeDecodeError is a ValueError
        return f"{type(e).__name__}: {e}"


def python_counts(text):
    """{functions: {qualname: counts}, bodies: {`<module>` | class qualname: counts}, names: bindings, refs: Counter
    of referenced names, lines, residue, calls} of a Python source."""
    tree = ast.parse(text)
    names = bindings(tree)
    return {"functions": {q: function_counts(f) for q, f in python_items.defs(tree.body, "")
                          if not isinstance(f, ast.ClassDef)},
            "bodies": {q: body_counts(line, stmts) for q, line, stmts in python_items.bodies(tree)},
            "names": names, "residue": python_items.residue(tree, text, names),
            "boundary": python_items.boundary(tree),
            "calls": [call_shape(n) for n in ast.walk(tree) if isinstance(n, ast.Call)],
            "refs": collections.Counter(n.id if isinstance(n, ast.Name) else n.attr for n in ast.walk(tree)
                                        if isinstance(n, (ast.Name, ast.Attribute))),
            "lines": len(text.splitlines())}


def bindings(tree):
    """{qualname: {name, line, local, exempt}} of the source's imports and its module's and classes' classes and
    functions; local when only references in this file count, as for every import but an explicit re-export (`x as x`),
    exempt when no unreferenced finding names it."""
    imported = itertools.chain.from_iterable(
        ((a.asname or a.name.split(".")[0], a.asname == a.name, n) for a in n.names if a.name != "*")
        for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)))
    imports = {name: {"name": name, "line": n.lineno, "local": not exported,
                      "exempt": getattr(n, "module", None) == "__future__"} for name, exported, n in imported}
    return {**imports, **{q: {"name": n.name, "line": n.lineno, "local": "." not in q and n.name.startswith("_"),
                              "exempt": bool(n.decorator_list) or n.name == "main"
                              or (n.name.startswith("__") and n.name.endswith("__"))}
                          for q, n in python_items.defs(tree.body, "")}}


def function_counts(f):
    body = f.body[1:] if ast.get_docstring(f) is not None else f.body
    module = ast.Module(body=body, type_ignores=[])
    nodes = list(ast.walk(module))[1:]
    a = f.args
    params = [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg] if x]
    dense = ([("nested_conditional", n.lineno) for n in nodes
              if isinstance(n, ast.IfExp) and sum(isinstance(m, ast.IfExp) for m in ast.walk(n)) > 1]
             + [(comprehension_rule(n), n.lineno) for n in nodes
                if isinstance(n, COMPREHENSIONS) and len(n.generators) > 1])
    returns = max((len(n.value.elts) if isinstance(n.value, ast.Tuple) else int(n.value is not None)
                   for n in own_returns(body)), default=0)
    return {"line": f.lineno, "body": ast.dump(module),
            "statements": sum(isinstance(n, ast.stmt) for n in nodes),
            "nesting": block_depth(body, 0),
            "branches": sum(isinstance(n, BRANCHES) for n in nodes),
            "params": len(params) - (params[:1] in (["self"], ["cls"])), "returns": returns,
            "kwargs": a.kwarg is not None, "private": python_items.is_private(f.name), "dense": dense, "defaults": python_items.default_params(f)}


def own_returns(nodes):
    """The return statements among nodes and their children but those a nested function or class holds."""
    for n in nodes:
        if isinstance(n, ast.Return):
            yield n
        if not isinstance(n, SCOPES):
            yield from own_returns(ast.iter_child_nodes(n))


def body_counts(line, stmts):
    """A module or class body's counts; an assignment directly in it is not a statement, its branches are."""
    nodes = list(itertools.chain.from_iterable(ast.walk(s) for s in stmts))
    return {"line": line,
            "statements": sum(isinstance(n, ast.stmt) for n in nodes)
            - sum(isinstance(s, python_items.ASSIGNMENTS) for s in stmts),
            "nesting": block_depth(stmts, 0),
            "branches": sum(isinstance(n, BRANCHES) for n in nodes)}


def call_shape(call):
    """(callee name, positional count, keyword names) of a call; a starred argument passes every position, a
    ** argument (keyword None) every keyword."""
    f = call.func
    count = float("inf") if any(isinstance(x, ast.Starred) for x in call.args) else len(call.args)
    return f.id if isinstance(f, ast.Name) else getattr(f, "attr", ""), count, {k.arg for k in call.keywords}




def comprehension_rule(n):
    """flatten_fors when two for only flatten: the second iterates the first's target, no if, no conditional."""
    bound = {m.id for m in ast.walk(n.generators[0].target) if isinstance(m, ast.Name)}
    flat = (len(n.generators) == 2 and not any(g.ifs for g in n.generators)
            and not any(isinstance(m, ast.IfExp) for m in ast.walk(n))
            and any(isinstance(m, ast.Name) and m.id in bound for m in ast.walk(n.generators[1].iter)))
    return "flatten_fors" if flat else "comprehension_fors"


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


def python_findings(olds, news, limits):
    """Findings of the change from olds to news, {path: python_counts}; a function whose body matches a
    removed function's body is moved, and measured as an edit of it."""
    was_at, now_at = places(olds), places(news)
    moved = {c["body"]: c for k, c in was_at.items() if k not in now_at}
    functions = [function_findings(p, q, c, was_at.get((p, q)) or moved.get(c["body"]),
                                   {"refs": news[p]["refs"], "limits": limits})
                 for (p, q), c in now_at.items()]
    files = [size_finding({"file": p, "line": 1, "name": "", "edited": p in olds}, "file_lines",
                          news[p]["lines"], olds[p]["lines"] if p in olds else None, limits["file_lines"]) for p in news]
    bodies = [body_findings(p, news[p], olds.get(p), limits) for p in news]
    return list(itertools.chain.from_iterable(functions + bodies)) + [f for f in files if f]


def body_findings(path, now, was, limits):
    """Limit and growth findings of a file's module and class bodies (a Go file's `<package>` body), now and was its
    counts."""
    before = (was or {}).get("bodies", {})
    sites = [({"file": path, "line": c["line"], "name": q, "edited": q in before}, c, before.get(q, {}))
             for q, c in now.get("bodies", {}).items()]
    found = [size_finding(site, m, c[m], old.get(m), limits[m])
             for (site, c, old), m in itertools.product(sites, BODY_METRICS)]
    return [f for f in found if f]


def function_findings(path, qual, now, was, context):
    """context is {refs: the file's refs, limits: {metric: limit}}."""
    site = {"file": path, "line": now["line"], "name": qual, "edited": was is not None}
    sizes = [size_finding(site, m, now[m], was and was[m], context["limits"][m]) for m in METRICS]
    changed = was is None or was["body"] != now["body"]
    dense = [rule_finding("dense", {**site, "line": line}, rule) for rule, line in now["dense"]] if changed else []
    split = [rule_finding("split", site, rule) for rule in split_rules(qual, now, context["refs"])] if was is None else []
    return [f for f in sizes if f] + dense + split


def split_rules(qual, now, refs):
    """The split rules a new private function with one call site breaks."""
    name = qual.rsplit(".", 1)[-1]
    if not now["private"] or refs[name] != 1:
        return []
    return [rule for rule, hit in (("private_params", now["params"] >= SPLIT_PARAMS), ("private_kwargs", now["kwargs"]),
                                   ("numbered_name", re.search(r"\d$", name) is not None),
                                   ("private_returns", now["returns"] >= SPLIT_RETURNS)) if hit]


def reference_findings(top, olds, news):
    """Orphan (high) of a definition whose non-test references the change took from some to none, unreferenced
    (low) of a new one with none; olds and news are {path: python_counts}."""
    added = set(itertools.chain.from_iterable(
        ((p, q) for q in c["names"] if p not in olds or q not in olds[p]["names"]) for p, c in news.items()))
    dropped = set().union(*(c["refs"] - news.get(p, {"refs": collections.Counter()})["refs"] for p, c in olds.items()))
    languages = {os.path.splitext(p)[1] for p in {**olds, **news}}
    now_files = {**mentioning(top, dropped | {news[p]["names"][q]["name"] for p, q in added}, languages, news), **news}
    base_files = {**{p: c for p, c in now_files.items() if p not in news}, **olds}
    # a binding counts references only from files of its own language
    totals = {x: [sum((c["refs"] for p, c in files.items() if p.endswith(x)), collections.Counter())
                  for files in (base_files, now_files)] for x in languages}
    sites = itertools.chain.from_iterable(
        ((p, q, d) for q, d in c["names"].items() if d["name"] in dropped or (p, q) in added)
        for p, c in now_files.items())
    findings = [reference_finding({"file": p, "line": d["line"], "name": q, "edited": (p, q) not in added}, d,
                                  [base_files.get(p, {"refs": collections.Counter()})["refs"],
                                   now_files[p]["refs"]] if d["local"] else totals[os.path.splitext(p)[1]])
                for p, q, d in sites]
    return [f for f in findings if f]


def residue_findings(top, olds, news):
    """Residue of the items news hold and no file of olds holds, {path: python_counts}; a default parameter only
    when no call in the working tree passes it."""
    was = {r[:3] for r in itertools.chain.from_iterable(c["residue"] for c in olds.values())}
    added = list(itertools.chain.from_iterable(
        ((p, r) for r in c["residue"] if r[:3] not in was) for p, c in news.items()))
    defaulted = {callee_name(r[1]) for _, r in added if r[0] == "unused_default"}
    calls = list(itertools.chain.from_iterable(
        c["calls"] for c in {**mentioning(top, defaulted, {".py"}, news), **news}.values()))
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
             "level": "medium" if r[0] == "outside_import" else "high", "detail": detail(r)} for p, r in outside + private]


def detail(rule):
    """A boundary finding's detail: an outside import's says how to clear it."""
    if rule[0] != "outside_import":
        return rule[2]
    return f"{rule[2]}: list its contract in the stage's uses or in plan.json existing"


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


def candidate_findings(top, listed, olds, news):
    """Candidates (low) naming, for each new function but a dunder, each function of its directory's listed Python
    files at base with the same last name word and parameter count, unless 3 or more of the directory's files use
    that last word."""
    was_at, now_at = places(olds), places(news)
    bodies = {c["body"] for c in was_at.values()}
    new = [(p, q, c) for (p, q), c in now_at.items()
           if (p, q) not in was_at and c["body"] not in bodies and not q.endswith("__")]
    dirs = {os.path.dirname(p) for p, _, _ in new}
    others = python_parsed([p for p in listed if p.endswith(".py") and p not in news and os.path.dirname(p) in dirs
                            and os.path.isfile(os.path.join(top, p))], lambda p: read_text(os.path.join(top, p)))[0]
    # a base function the change deletes is no reuse candidate: it moved or went, so nothing is left to reuse
    existing = {**places(others), **{k: v for k, v in was_at.items() if k in now_at}}
    # a last word that 3 or more files of a directory use (main, args, `*_of`) is a convention, not a sign of reuse
    files_by = collections.defaultdict(set)
    for (ep, eq) in [*existing, *((p, q) for p, q, _ in new)]:
        files_by[(os.path.dirname(ep), last_word(eq))].add(ep)
    pairs = itertools.product(new, existing.items())
    return [{**rule_finding("candidate", {"file": p, "line": c["line"], "name": q, "edited": False}, "candidate"),
             "level": "low", "detail": f"{ep}:{eq}"} for (p, q, c), ((ep, eq), e) in pairs
            if os.path.dirname(ep) == os.path.dirname(p) and last_word(eq) == last_word(q) and e["params"] == c["params"]
            and len(files_by[(os.path.dirname(p), last_word(q))]) < 3]


def last_word(qual):
    return qual.rsplit(".", 1)[-1].strip("_").rsplit("_", 1)[-1].lower()


def callee_name(qual):
    """The name a call of the function uses: its class's for an `__init__`, called as `Klass(...)`."""
    parts = qual.rsplit(".", 2)
    return parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1]


def passed(calls, qual, param, index):
    """Whether a call of the function passes param, by keyword or, when index is not None, by position; an
    `__init__` is called through its class or through super()."""
    names = {qual.rsplit(".", 1)[-1], callee_name(qual)}
    return any(callee in names and (param in keys or None in keys or (index is not None and count > index))
               for callee, count, keys in calls)


def mentioning(top, names, languages, parsed):
    """{path: counts} of the working tree's non-test files of the languages (".py", ".go") holding any of names as
    a word, but for the paths parsed already holds."""
    if not names:
        return {}
    run = subprocess.run(["git", "-C", top, "grep", "--untracked", "-lzwFf", "-", "--", *("*" + x for x in languages)],
                         input="\n".join(names), check=False, capture_output=True, text=True)
    if run.returncode > 1:  # 1 is no match
        raise subprocess.CalledProcessError(run.returncode, run.args, run.stdout, run.stderr)
    found = [p for p in run.stdout.split("\0") if p and not is_test(p) and p not in parsed]
    go = go_counts.counts({p: read_text(os.path.join(top, p)) for p in found if p.endswith(".go")})[0]
    python = python_parsed([p for p in found if p.endswith(".py")], lambda p: read_text(os.path.join(top, p)))[0]
    return {**go, **python}


def reference_finding(site, binding, refs):
    """refs is the [base, now] Counter of references that count for the binding."""
    was, now = (r[binding["name"]] for r in refs)
    if now or (not was and (site["edited"] or binding["exempt"])):
        return None
    orphan = was > 0
    return {"kind": "orphan" if orphan else "unreferenced", **site, "metric": "references", "value": 0, "limit": 1,
            "level": "high" if orphan else "low", "detail": f"was {was}" if orphan else ""}


def size_finding(site, metric, value, was, limit):
    """A limit finding, or growth when an over-limit value at base grew; None within the limit or not grown."""
    if value <= limit or (was is not None and was > limit and value <= was):
        return None
    level = level_of(value / limit)
    grown = was is not None and was > limit
    return {"kind": "growth" if grown else "limit", **site, "metric": metric, "value": value, "limit": limit,
            "level": growth_level(metric, level) if grown else level,
            "detail": f"was {was}" if grown else ""}


def growth_level(metric, level):
    return "medium" if metric == "file_lines" else LEVELS[min(LEVELS.index(level) + 1, 2)]


def level_of(ratio):
    if ratio <= 1.25:
        return "low"
    return "medium" if ratio <= 1.5 else "high"


def rule_finding(kind, site, rule):
    return {"kind": kind, **site, "metric": rule, "value": 1, "limit": 0, "level": "low" if rule == "flatten_fors" else "medium",
            "detail": ""}


def allowed(finding, allow):
    """Whether a brief allow entry covers the finding's metric up to its value."""
    where = f"{finding['file']}:{finding['name']}" if finding["name"] else finding["file"]
    return any(a["where"] == where and a["metric"] == finding["metric"] and finding["value"] <= a["value"]
               for a in allow)


def is_high(result):
    return any(f["level"] == "high" for f in result["findings"])


def stage_scope(brief, existing):
    """The brief's allow, the file part of every existing contract, and the functions and classes it provides: a
    module the plan names may be imported whether or not the stage's uses list it, and a provided contract is not
    unreferenced while its user is still to be built."""
    shapes = (re.match(r"\s*(\w+)\s*\(", c["shape"]) for c in brief["provides"] if c["kind"] in ("function", "class"))
    return {"allow": brief.get("allow", []),
            "contract_paths": sorted({e["path"].split(":")[0] for e in existing}),
            "provided": sorted({m.group(1) for m in shapes if m})}


def plan_existing(plan_dir):
    """plan.json's existing contracts, and each contract a stage of the plan provides with that stage's non-test
    files as its path: the interfaces a stage that uses them may import."""
    plan = load_json(os.path.join(plan_dir, "plan.json"))
    contracts = list(plan["existing"])
    for pdir in (os.path.join(plan_dir, ph["dir"]) for ph in plan["phases"]):
        for name in sorted(filter(STAGE_FILE.fullmatch, os.listdir(pdir))):
            brief = load_json(os.path.join(pdir, name))["brief"]
            paths = [f["path"] for f in brief.get("files", []) if not is_test(f["path"])]
            contracts += [{"name": c["name"], "path": p} for c, p in itertools.product(brief.get("provides", []), paths)]
    return contracts


def measure_stage(top, base, plan_dir, preexisting, brief, existing):
    """measure() of the stage's brief files, less the preexisting paths and the plan directory's; in a scaffold
    stage without the unreferenced, unused-parameter and unused-default findings; under fail_level medium each medium finding is high."""
    plan_rel = os.path.relpath(os.path.realpath(plan_dir), top)
    paths = [f["path"] for f in brief["files"]
             if f["path"] not in preexisting and not (f["path"] + "/").startswith(plan_rel + "/")]
    settings = load_settings(top, plan_dir)
    result = measure(top, base, paths, settings, stage_scope(brief, existing))
    # a scaffold stage's mock bodies ignore their parameters and wait for callers; the phase review, measured
    # separately, still finds any mock left at the phase's end
    scaffold = brief.get("kind") in SCAFFOLD_KINDS
    promoted = {"medium": "high"} if settings["fail_level"] == "medium" else {}
    return {**result, "findings": [{**f, "level": promoted.get(f["level"], f["level"])} for f in result["findings"]
                                   if not (scaffold and (f["kind"], f["metric"]) in SCAFFOLD_FINDINGS)]}

