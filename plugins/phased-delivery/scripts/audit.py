#!/usr/bin/env python3
"""Measure a whole repository against the practice limits and rank its hotspots.

Usage:
  audit.py --repo DIR [--hotspots N] [--review --available PATH [--table PATH]] [--out PATH]

Prints a Markdown report: ## Hotspots (the N files and functions with the
highest score, default 10), ## Findings (every finding, by file) and
## Not measured. Every listed non-test .py and .go file is measured as new,
so no finding compares with a base. A score sums 1 per low, 3 per medium
and 9 per high finding. --out also writes the report to PATH, which must be
outside DIR. --review runs the structure and reuse reviewer guides headless
(claude-build.sh, on the pair select-models.py routes for the pass role
from the --available models) on each of the top N hotspots, in a temporary copy of
DIR's listed files, and adds their findings under each hotspot as refactor
suggestions; a pass that exits non-zero or writes no valid review file is
noted as not reviewed. Settings come from DIR's .phased-delivery/helpers.json. Never
writes in DIR. Exit 2 on an invalid settings file or an --out inside DIR.
"""

import argparse
import importlib.util
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile

_measure_spec = importlib.util.spec_from_file_location("measure", os.path.join(os.path.dirname(__file__), "measure.py"))
measure = importlib.util.module_from_spec(_measure_spec)
_measure_spec.loader.exec_module(measure)
_settings_spec = importlib.util.spec_from_file_location(
    "practice_settings", os.path.join(os.path.dirname(__file__), "practice_settings.py"))
practice_settings = importlib.util.module_from_spec(_settings_spec)
_settings_spec.loader.exec_module(practice_settings)
WEIGHTS = {"low": 1, "medium": 3, "high": 9}
# Every first import of a third-party package would be an outside_import: nothing is added in an audit.
DROPPED_METRICS = {"outside_import"}
HERE = os.path.dirname(os.path.abspath(__file__))
GUIDES = os.path.join(HERE, "..", "skills", "implement-in-phases")
PASSES = ("structure", "reuse")


def listed(top):
    """The repository's listed files: tracked, and untracked but not ignored."""
    names = measure.git(top, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    return [p for p in names if os.path.isfile(os.path.join(top, p))]


def measure_all(top, settings):
    """{findings, not_measured, hotspots}: every listed non-test .py and .go file under top measured as new."""
    paths = [p for p in listed(top) if p.endswith((".py", ".go")) and not measure.plan_check.is_test(p)]
    # The empty tree: every path is absent at the base, so each file is measured as new.
    empty = measure.git(top, "hash-object", "-t", "tree", os.devnull).strip()
    result = measure.measure(top, empty, paths, settings, {"allow": [], "contract_paths": []})
    findings = [f for f in result["findings"] if f["metric"] not in DROPPED_METRICS]
    return {"findings": findings, "not_measured": result["not_measured"], "hotspots": hotspots(findings)}


def hotspots(findings):
    """[{file, line, name, score, findings}] per (file, name), highest score first, then file, then name."""
    key = lambda f: (f["file"], f["name"])
    groups = [(site, list(found)) for site, found in itertools.groupby(sorted(findings, key=key), key)]
    spots = [{"file": file, "line": min(f["line"] for f in found), "name": name,
              "score": sum(WEIGHTS[f["level"]] for f in found), "findings": found}
             for (file, name), found in groups]
    return sorted(spots, key=lambda s: (-s["score"], s["file"], s["name"]))


def finding_line(f):
    site = f"line {f['line']} {f['name']}".rstrip()
    detail = f" ({f['detail']})" if f["detail"] else ""
    return f"- {f['level']} {f['kind']} {site}: {f['metric']} {f['value']}/{f['limit']}{detail}"


def route(available, table):
    """The pass role's pair {model, effort, cap_usd} of the AVAILABLE models."""
    r = subprocess.run([sys.executable, os.path.join(HERE, "select-models.py"), "route", available,
                        *(["--table", table] if table else []), "--role", "pass"],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def review_pass(copy, out, spot, kind, pair):
    """The report lines of one reviewer pass on SPOT, run in COPY with its inputs and output in OUT."""
    os.makedirs(out)
    # Inside the copy, where the call may write; the copy is removed with the temporary folder.
    path = os.path.join(copy, ".audit-reviews", f"{os.path.basename(out)}.json")
    inputs = os.path.join(out, "inputs.md")
    with open(inputs, "w") as f:
        f.write("\n".join(["", "## Inputs", "", f"- Audit hotspot: `{spot['file']}:{spot['line']}` {spot['name']}",
                           "- Round: 1", "- Measured findings:", *("  " + finding_line(x) for x in spot["findings"]),
                           f"- Review file to write: `{path}`", ""]))
    r = subprocess.run(["sh", os.path.join(HERE, "claude-build.sh"), copy, inputs, pair["model"], pair["effort"],
                        str(pair["cap_usd"]), out, os.path.join(GUIDES, f"{kind}-reviewer.md")],
                       capture_output=True, text=True)
    if r.returncode:
        return [f"- {kind}: not reviewed (exit {r.returncode})"]
    try:
        with open(path) as f:
            found = json.load(f)["findings"]
        return [f"- {kind} suggestion: {x['level']} {x['kind']} line {x['line']}: {x['evidence']}" for x in found]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return [f"- {kind}: not reviewed (no valid review file: {type(e).__name__} {e})"]


def review(top, spots, pair):
    """Per hotspot, the lines of its structure and reuse passes, run in one temporary copy of top's listed files."""
    with tempfile.TemporaryDirectory(prefix="audit-") as tmp:
        copy = os.path.join(tmp, "repo")
        for p in listed(top):
            os.makedirs(os.path.dirname(os.path.join(copy, p)), exist_ok=True)
            shutil.copy2(os.path.join(top, p), os.path.join(copy, p))
        return [list(itertools.chain.from_iterable(
                    review_pass(copy, os.path.join(tmp, "calls", f"{i:02d}-{kind}"), spot, kind, pair)
                    for kind in PASSES))
                for i, spot in enumerate(spots, 1)]


def report(result, count, reviews=()):
    """The Markdown report: hotspots first, with REVIEWS' lines under each, then every finding by file, then
    what was not measured."""
    ranked = itertools.zip_longest(result["hotspots"][:count], reviews, fillvalue=[])
    spots = [f"{i}. `{s['file']}:{s['line']}` {s['name'] or '(file)'} score {s['score']}\n"
             + "\n".join("   " + line for line in [*map(finding_line, s["findings"]), *lines])
             for i, (s, lines) in enumerate(ranked, 1)]
    by_file = itertools.groupby(sorted(result["findings"], key=lambda f: (f["file"], f["line"])), lambda f: f["file"])
    files = [f"### {file}\n\n" + "\n".join(finding_line(f) for f in found) for file, found in by_file]
    missing = [f"- {p}" for p in result["not_measured"]]
    return "\n\n".join(["# Audit", "## Hotspots", "\n".join(spots) or "none", "## Findings", *(files or ["none"]),
                        "## Not measured", "\n".join(missing) or "none"]) + "\n"


def inside(path, top):
    return os.path.commonpath([os.path.realpath(path), top]) == top


def parse_args(argv):
    p = argparse.ArgumentParser(prog="audit.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", required=True)
    p.add_argument("--hotspots", type=int, default=10)
    p.add_argument("--review", action="store_true")
    p.add_argument("--available")
    p.add_argument("--table")
    p.add_argument("--out")
    a = p.parse_args(argv)
    if a.review and not a.available:
        p.error("--review needs --available")
    return a


def main(argv):
    a = parse_args(argv)
    top = os.path.realpath(subprocess.run(["git", "-C", a.repo, "rev-parse", "--show-toplevel"], capture_output=True,
                                          text=True, check=True).stdout.strip())
    if a.out and inside(a.out, top):
        print(f"audit.py: --out {a.out} is inside {top}; the audit never writes in the repository", file=sys.stderr)
        return 2
    try:
        settings = practice_settings.load_settings(top, None)
    except ValueError as e:
        print(f"audit.py: {e}", file=sys.stderr)
        return 2
    result = measure_all(top, settings)
    reviews = review(top, result["hotspots"][:a.hotspots], route(a.available, a.table)) if a.review else ()
    text = report(result, a.hotspots, reviews)
    print(text, end="")
    if a.out:
        with open(a.out, "w") as out:
            out.write(text)
    return 0


if __name__ == "__main__":  # the command runs pd; old scripts and the parity tests still load the module body
    import pd_command
    sys.exit(pd_command.run("audit", sys.argv[1:]))
