"""Run the practice settings' linters on the changed files the measurer does not parse."""

import fnmatch
import itertools
import os
import re
import subprocess

from . import text

TIMEOUT = 120
# gcc-style report line: path:line: message or path:line:col: message
REPORT = re.compile(r"^(?P<path>[^:]+):(?P<line>\d+):(?:\d+:)?\s*(?P<detail>.*)$")


def lint_findings(top, paths, linters, base_text):
    """{findings: [lint finding], reasons: ["<path>: <reason>"], covered: [path a linter ran on]} of the linters
    matching paths, each run from top; base_text(path) is the base's text, None when absent."""
    # a path starting with - would be read as an option by most linters (D8)
    dashed = [p for p in paths if p.startswith("-") and linted_by(p, linters)]
    runs = [entry_result(top, e, [p for p in paths if not p.startswith("-") and linted_by(p, [e])], base_text)
            for e in linters]
    return {"findings": list(itertools.chain.from_iterable(r["findings"] for r in runs)),
            "reasons": [f"{p}: starts with '-', never passed to a linter" for p in dashed]
            + list(itertools.chain.from_iterable(r["reasons"] for r in runs)),
            "covered": list(itertools.chain.from_iterable(r["covered"] for r in runs))}


def linted_by(path, linters):
    return any(fnmatch.fnmatch(path, e["files"]) for e in linters)


def entry_result(top, entry, passed, base_text):
    """The lint_findings parts of one entry run once on the passed paths."""
    if not passed:
        return {"findings": [], "reasons": [], "covered": []}
    name = entry["command"][0]
    try:
        run = subprocess.run([*entry["command"], *passed], cwd=top, check=False, capture_output=True, text=True,
                             timeout=TIMEOUT)
    except OSError as e:
        return failed(passed, f"{name} could not start: {e.strerror or e}")
    except subprocess.TimeoutExpired:
        return failed(passed, f"{name} timed out after {TIMEOUT} s")
    lines = f"{run.stdout}\n{run.stderr}".splitlines()
    reports = [m for m in map(REPORT.match, lines) if m and m["path"] in passed]
    if run.returncode != 0 and not reports:
        return failed(passed, f"{name} exited {run.returncode} with no report line")
    bases = {p: base_text(p) for p in {m["path"] for m in reports}}
    added = {p: text.added_lines(b or "", text.text_of(os.path.join(top, p)) or "") for p, b in bases.items()}
    return {"findings": [{"kind": "lint", "file": m["path"], "line": int(m["line"]), "name": "", "metric": name,
                          "value": 1, "limit": 0, "level": entry["level"], "edited": bases[m["path"]] is not None,
                          "detail": m["detail"]} for m in reports if int(m["line"]) in added[m["path"]]],
            "reasons": [], "covered": passed}


def failed(passed, reason):
    return {"findings": [], "reasons": [f"{p}: {reason}" for p in passed], "covered": []}
