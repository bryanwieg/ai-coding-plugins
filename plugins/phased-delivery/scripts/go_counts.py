"""Counts of Go sources in the shape measure.py's python_counts gives, from scripts/measure-go."""

import collections
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile

PROGRAM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "measure-go")
_items_spec = importlib.util.spec_from_file_location(
    "python_items", os.path.join(os.path.dirname(__file__), "python_items.py"))
python_items = importlib.util.module_from_spec(_items_spec)
_items_spec.loader.exec_module(python_items)


def counts(texts):
    """({key: counts}, {key: not-measured reason}) of the Go sources {key: text}."""
    if not texts:
        return {}, {}
    if shutil.which("go") is None:
        return {}, dict.fromkeys(texts, "go not found")
    code, out = run_go(texts)
    if code == 0:
        return {k: file_counts(out, k, t) for k, t in texts.items()}, {}
    if len(texts) == 1:
        return {}, {k: out for k in texts}
    parts = [counts({k: t}) for k, t in texts.items()]
    return ({k: c for found, _ in parts for k, c in found.items()},
            {k: r for _, failed in parts for k, r in failed.items()})


def run_go(texts):
    """(exit code, measure-go's output with each key for its temporary path, or its error) of the sources;
    run from scripts/measure-go with absolute paths so no go.mod of the measured repository applies."""
    with tempfile.TemporaryDirectory() as tmp:
        paths = {os.path.join(tmp, str(i), os.path.basename(k)): k for i, k in enumerate(texts)}
        for path, key in paths.items():
            os.mkdir(os.path.dirname(path))
            with open(path, "w", encoding="utf-8") as f:
                f.write(texts[key])
        run = subprocess.run(["go", "run", "main.go", "--", *paths], cwd=PROGRAM, capture_output=True, text=True)
    if run.returncode != 0:
        return run.returncode, "".join(run.stderr.replace(p, k) for p, k in paths.items()
                                       if p in run.stderr).strip() or run.stderr.strip()
    out = json.loads(run.stdout)
    return 0, {"functions": [{**f, "file": paths[f["file"]]} for f in out["functions"]],
               **{part: {paths[p]: v for p, v in out[part].items()}
                  for part in ("definitions", "identifiers", "lines", "residue")}}


def file_counts(out, key, text):
    """python_counts' shape of one file; Go names count references across the repository."""
    functions = [f for f in out["functions"] if f["file"] == key]
    names = {d["name"]: {"name": d["name"].rsplit(".", 1)[-1], "line": d["line"], "local": False,
                         "exempt": d["method"] or d["name"] in ("main", "init")} for d in out["definitions"][key]}
    return {"functions": {f["name"]: {**f, "kwargs": False, "dense": [], "defaults": {},
                                      "private": f["name"].rsplit(".", 1)[-1][:1].islower()} for f in functions},
            "names": names, "residue": residue(functions, out["residue"][key], names, text),
            "boundary": [], "calls": [],
            "refs": collections.Counter(out["identifiers"][key]), "lines": out["lines"][key]}


def residue(functions, items, names, text):
    """(rule, qualname, detail, line) of measure-go's residue items, the file's change comments and old names."""
    notes = [("change_comment", enclosing(functions, i), line.strip(), i)
             for i, line in enumerate(text.splitlines(), 1)
             if python_items.CHANGE_NOTE.search(line.partition("//")[2])]
    return ([(r["rule"], r["name"], r["detail"], r["line"]) for r in items] + notes
            + [("old_name", q, "", d["line"]) for q, d in names.items()
               if python_items.RESIDUE_NAME.search("_".join(re.split(r"_|(?<=[a-z0-9])(?=[A-Z])", d["name"])))])


def enclosing(functions, line):
    return next((f["name"] for f in functions if f["line"] <= line <= f["end"]), "")
