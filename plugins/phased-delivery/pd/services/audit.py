"""The repository audit: every listed non-test file measured as new, its hotspots ranked and, with a pair,
reviewed by the structure and reuse passes."""

import itertools
import json
import os
import shutil
import tempfile

from pd.data.files import validate
from pd.data.plan import call_schema, is_test
from pd.effects.models import Models
from pd.effects.system import Clock, Runner
from pd.measure import git, measure
from pd.measure.helper_candidates import helper_candidates
from pd.measure.lint import linted_by
from pd.render.audit import finding_line
from pd.services.calls import GUIDES, SCHEMA_KINDS, call_limits

WEIGHTS = {"low": 1, "medium": 3, "high": 9}
# Every first import of a third-party package would be an outside_import: nothing is added in an audit.
DROPPED_METRICS = {"outside_import"}
PASSES = ("structure", "reuse")


def audit(top: str, settings: dict, hotspots: int, pair: dict | None) -> dict:
    """{findings, not_measured, hotspots, reviews, candidates}: reviews only with a pair, one list of lines per
    hotspot."""
    listed = _listed(top)
    # a file only a linters glob matches is measured too, so measure() lints it
    paths = [p for p in listed if not is_test(p) and (p.endswith((".py", ".go")) or linted_by(p, settings["linters"]))]
    # The empty tree: every path is absent at the base, so each file is measured as new.
    empty = git(top, "hash-object", "-t", "tree", os.devnull).strip()
    result = measure(top, empty, paths, settings, {"allow": [], "contract_paths": []})
    findings = [f for f in result["findings"] if f["metric"] not in DROPPED_METRICS]
    spots = _ranked(findings)
    reviews = _review(top, spots[:hotspots], pair) if pair else []
    return {"findings": findings, "not_measured": result["not_measured"], "hotspots": spots, "reviews": reviews,
            "candidates": helper_candidates(top, listed, settings)}


def _listed(top: str) -> list[str]:
    """The repository's listed files: tracked, and untracked but not ignored."""
    names = git(top, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    return [p for p in names if os.path.isfile(os.path.join(top, p))]


def _spot(file: str, name: str, found: list[dict]) -> dict:
    return {"file": file, "line": min(f["line"] for f in found), "name": name,
            "score": sum(WEIGHTS[f["level"]] for f in found), "findings": found}


def _ranked(findings: list[dict]) -> list[dict]:
    """[{file, line, name, score, findings}] per (file, name), highest score first, then file, then name."""
    key = lambda f: (f["file"], f["name"])
    spots = [_spot(*site, list(found)) for site, found in itertools.groupby(sorted(findings, key=key), key)]
    return sorted(spots, key=lambda s: (-s["score"], s["file"], s["name"]))


def _review(top: str, spots: list[dict], pair: dict) -> list[list[str]]:
    """Per hotspot, the lines of its structure and reuse passes, run in one temporary copy of top's listed files."""
    with tempfile.TemporaryDirectory(prefix="audit-") as tmp:
        copy = os.path.join(tmp, "repo")
        _copied(top, copy)
        clock = Clock()
        models = Models(Runner(clock), clock, copy)
        reviews = []
        for i, spot in enumerate(spots, 1):
            lines = []
            for kind in PASSES:
                out = os.path.join(tmp, "calls", f"{i:02d}-{kind}")
                os.makedirs(out)
                # Inside the copy, where the call may write; the copy is removed with the temporary folder.
                review = os.path.join(copy, ".audit-reviews", f"{os.path.basename(out)}.json")
                path = None if kind in SCHEMA_KINDS else review
                result = models.call(GUIDES[kind], _pass_inputs(spot, path), None, _pass_pair(kind, pair), out,
                                     call_limits())
                lines += _pass_lines(kind, result, path)
            reviews.append(lines)
        return reviews


def _copied(top: str, copy: str) -> None:
    """Copies top's listed files into copy."""
    for p in _listed(top):
        os.makedirs(os.path.dirname(os.path.join(copy, p)), exist_ok=True)
        shutil.copy2(os.path.join(top, p), os.path.join(copy, p))


def _pass_pair(kind: str, pair: dict) -> dict:
    """The pair of kind's pass: the structure pass answers in structured output, the reuse pass in its file."""
    return {**pair, "json_schema": call_schema(kind)} if kind in SCHEMA_KINDS else pair


def _pass_inputs(spot: dict, path: str | None) -> list[str]:
    """The input lines of a reviewer pass on spot, writing its review file at path when one is given."""
    return [f"- Audit hotspot: `{spot['file']}:{spot['line']}` {spot['name']}", "- Round: 1",
            "- Measured findings:", *("  " + finding_line(x) for x in spot["findings"]),
            *([f"- Review file to write: `{path}`"] if path else [])]


def _pass_lines(kind: str, result, path: str | None) -> list[str]:
    """The report lines of a pass's result, its findings from structured output or, given a path, its review file."""
    if result.exit:
        return [f"- {kind}: not reviewed (exit {result.exit})"]
    if path is None:
        return _structured_lines(kind, result.structured)
    try:
        with open(path) as f:
            found = json.load(f)["findings"]
        return [_suggestion(kind, x) for x in found]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return [f"- {kind}: not reviewed (no valid review file: {type(e).__name__} {e})"]


def _structured_lines(kind, report):
    problems = validate(report, call_schema(kind))
    if not problems:
        return [_suggestion(kind, x) for x in report["findings"]]
    where, problem = problems[0]
    return [f"- {kind}: not reviewed (no valid structured report: {where + ': ' if where else ''}{problem})"]


def _suggestion(kind, x):
    # a structured finding gives a null level or kind when it has none
    words = [w for w in (x.get("level"), x.get("kind")) if w]
    return f"- {kind} suggestion: {' '.join([*words, 'line', str(x['line'])])}: {x['evidence']}"
