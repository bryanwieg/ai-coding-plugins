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
import itertools
import json
import os
import re
import subprocess
import sys

# plan-check.py's TESTY, copied: build-check's test stub execs this file away from plan-check.py
TESTY = re.compile(r"(^|/)tests?/|(^|/)test_|\.test\.|::test_")
TEST_ENDINGS = ("_test.go", "_test.py", "conftest.py")
LIMITS = {"statements": 25, "nesting": 3, "branches": 8, "params": 5, "file_lines": 500}
METRICS = ("statements", "nesting", "branches", "params")
LEVELS = ["low", "medium", "high"]
NESTS = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.TryStar, ast.Match)
BRANCHES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.match_case)
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def measure(top, base, paths, settings, scope):
    """{findings, not_measured} of the paths' change from base to the working tree under top.

    settings is build.json's object; scope is {allow: the brief's allow list, contract_paths: [path]}.
    """
    kept = [p for p in paths if not is_test(p)]
    python = [p for p in kept if p.endswith(".py")]
    at_base = set(git(top, "ls-tree", "-r", "-z", "--name-only", base, "--", *python).split("\0")) if python else set()
    olds = {p: python_counts(git(top, "show", f"{base}:{p}")) for p in python if p in at_base}
    news = {p: python_counts(read_text(os.path.join(top, p))) for p in python if os.path.isfile(os.path.join(top, p))}
    findings = python_findings(olds, news) + reference_findings(top, olds, news)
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
    """{functions: {qualname: counts}, names: bindings, refs: Counter of referenced names, lines} of a Python
    source."""
    tree = ast.parse(text)
    return {"functions": {q: function_counts(f) for q, f in defs(tree.body, "") if not isinstance(f, ast.ClassDef)},
            "names": bindings(tree),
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
            "kwargs": a.kwarg is not None, "dense": dense}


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
