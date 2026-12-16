"""The repository audit: every listed non-test file measured as new, its hotspots ranked and, with a pair,
reviewed by the structure pass."""

import itertools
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
from pd.services.calls import GUIDES, call_limits

WEIGHTS = {"low": 1, "medium": 3, "high": 9}
# Every first import of a third-party package would be an outside_import: nothing is added in an audit.
DROPPED_METRICS = {"outside_import"}
KIND = "structure"  # the one reviewer pass of an audit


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
    """Per hotspot, the lines of its structure pass, run in one temporary copy of top's listed files."""
    with tempfile.TemporaryDirectory(prefix="audit-") as tmp:
        copy = os.path.join(tmp, "repo")
        _copied(top, copy)
        clock = Clock()
        models = Models(Runner(clock), clock, copy)
        reviews = []
        for i, spot in enumerate(spots, 1):
            out = os.path.join(tmp, "calls", f"{i:02d}-{KIND}")
            os.makedirs(out)
            result = models.call(GUIDES[KIND], _pass_inputs(spot), None, {**pair, "json_schema": call_schema(KIND)},
                                 out, call_limits())
            reviews.append(_pass_lines(result))
        return reviews


def _copied(top: str, copy: str) -> None:
    """Copies top's listed files into copy."""
    for p in _listed(top):
        os.makedirs(os.path.dirname(os.path.join(copy, p)), exist_ok=True)
        shutil.copy2(os.path.join(top, p), os.path.join(copy, p))


def _pass_inputs(spot: dict) -> list[str]:
    """The input lines of the reviewer pass on spot."""
    return [f"- Audit hotspot: `{spot['file']}:{spot['line']}` {spot['name']}", "- Round: 1",
            "- Measured findings:", *("  " + finding_line(x) for x in spot["findings"])]


def _pass_lines(result) -> list[str]:
    """The report lines of the pass's result, its findings from its structured output."""
    if result.exit:
        return [f"- {KIND}: not reviewed (exit {result.exit})"]
    problems = validate(result.structured, call_schema(KIND))
    if not problems:
        return [_suggestion(x) for x in result.structured["findings"]]
    where, problem = problems[0]
    return [f"- {KIND}: not reviewed (no valid structured report: {where + ': ' if where else ''}{problem})"]


def _suggestion(x):
    # a structured finding gives a null level or kind when it has none
    words = [w for w in (x.get("level"), x.get("kind")) if w]
    return f"- {KIND} suggestion: {' '.join([*words, 'line', str(x['line'])])}: {x['evidence']}"
