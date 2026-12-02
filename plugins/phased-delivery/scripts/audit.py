#!/usr/bin/env python3
"""Measure a whole repository against the practice limits and rank its hotspots.

Usage:
  audit.py --repo DIR [--hotspots N] [--out PATH]

Prints a Markdown report: ## Hotspots (the N files and functions with the
highest score, default 10), ## Findings (every finding, by file) and
## Not measured. Every listed non-test .py and .go file is measured as new,
so no finding compares with a base. A score sums 1 per low, 3 per medium
and 9 per high finding. --out also writes the report to PATH, which must be
outside DIR. Settings come from DIR's .phased-delivery/helpers.json. Never
writes in DIR. Exit 2 on an invalid settings file or an --out inside DIR.
"""

import argparse
import importlib.util
import itertools
import os
import subprocess
import sys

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


def measure_all(top, settings):
    """{findings, not_measured, hotspots}: every listed non-test .py and .go file under top measured as new."""
    listed = measure.git(top, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    paths = [p for p in listed if p.endswith((".py", ".go")) and not measure.is_test(p)
             and os.path.isfile(os.path.join(top, p))]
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


def report(result, count):
    """The Markdown report: hotspots first, then every finding by file, then what was not measured."""
    spots = [f"{i}. `{s['file']}:{s['line']}` {s['name'] or '(file)'} score {s['score']}\n"
             + "\n".join("   " + finding_line(f) for f in s["findings"])
             for i, s in enumerate(result["hotspots"][:count], 1)]
    by_file = itertools.groupby(sorted(result["findings"], key=lambda f: (f["file"], f["line"])), lambda f: f["file"])
    files = [f"### {file}\n\n" + "\n".join(finding_line(f) for f in found) for file, found in by_file]
    missing = [f"- {p}" for p in result["not_measured"]]
    return "\n\n".join(["# Audit", "## Hotspots", "\n".join(spots) or "none", "## Findings", *(files or ["none"]),
                        "## Not measured", "\n".join(missing) or "none"]) + "\n"


def inside(path, top):
    return os.path.commonpath([os.path.realpath(path), top]) == top


def main(argv):
    p = argparse.ArgumentParser(prog="audit.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", required=True)
    p.add_argument("--hotspots", type=int, default=10)
    p.add_argument("--out")
    a = p.parse_args(argv)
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
    text = report(measure_all(top, settings), a.hotspots)
    print(text, end="")
    if a.out:
        with open(a.out, "w") as out:
            out.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
