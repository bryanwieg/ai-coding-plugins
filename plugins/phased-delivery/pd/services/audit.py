import itertools
import os
import shutil
import tempfile

from pd.data.plan import call_schema, is_test
from pd.effects.models import CallResult
from pd.measure import git, measure
from pd.measure.helper_candidates import helper_candidates
from pd.measure.lint import linted_by
from pd.measure.text import text_of
from pd.render.audit import finding_line
from pd.rules.load import is_code
from pd.services.calls import route
from pd.services.planner_call import report_problem, routed_report
from pd.services.run_context import Halt
from pd.services.tools import standalone_context

WEIGHTS = {"low": 1, "medium": 3, "high": 9}
# Every first import of a third-party package would be an outside_import: nothing is added in an audit.
DROPPED_METRICS = {"outside_import"}
KIND = "structure"  # the one reviewer pass of an audit


def audit(top: str, settings: dict, hotspots: int, offered: tuple[str, str] | None) -> dict:
    """{findings, not_measured, hotspots, reviews, candidates}: reviews, one list of lines per hotspot, only with
    offered, the paths of the available file and the models table."""
    listed = _listed(top)
    # a document or data file only a linters glob matches is measured too, so measure() lints it
    paths = [p for p in listed if not is_test(p) and (p.endswith((".py", ".go")) or linted_by(p, settings["linters"])
                                                      or (is_code(p) and text_of(os.path.join(top, p)) is not None))]
    # The empty tree: every path is absent at the base, so each file is measured as new.
    empty = git(top, "hash-object", "-t", "tree", os.devnull).strip()
    result = measure(top, empty, paths, settings, {"allow": [], "contract_paths": []})
    findings = [f for f in result["findings"] if f["metric"] not in DROPPED_METRICS]
    spots = _ranked(findings)
    reviews = _review(top, spots[:hotspots], offered) if offered else []
    return {"findings": findings, "not_measured": result["not_measured"], "hotspots": spots, "reviews": reviews,
            "candidates": helper_candidates(top, listed, settings)}


def _listed(top: str) -> list[str]:
    names = git(top, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0")
    return [p for p in names if os.path.isfile(os.path.join(top, p))]


def _spot(file: str, name: str, found: list[dict]) -> dict:
    return {"file": file, "line": min(f["line"] for f in found), "name": name,
            "score": sum(WEIGHTS[f["level"]] for f in found), "findings": found}


def _ranked(findings: list[dict]) -> list[dict]:
    key = lambda f: (f["file"], f["name"])
    spots = [_spot(*site, list(found)) for site, found in itertools.groupby(sorted(findings, key=key), key)]
    return sorted(spots, key=lambda s: (-s["score"], s["file"], s["name"]))


def _review(top: str, spots: list[dict], offered: tuple[str, str]) -> list[list[str]]:
    """Review hotspots in a temporary copy. If a halt prevents further review, report the remaining hotspots as skipped."""
    with tempfile.TemporaryDirectory(prefix="audit-") as tmp:
        copy = os.path.join(tmp, "repo")
        git(tmp, "init", "-q", copy)  # codex exec refuses a folder outside a git repository
        _copied(top, copy)
        ctx = standalone_context(tmp, copy, offered)
        reviews = []
        try:
            for spot in spots:
                reviews.append(_pass_lines(_reviewed(ctx, spot)))
        except Halt as halt:
            if halt.reason != "no-tool" and not halt.final:
                raise
            reviews += [[f"- {KIND}: not reviewed ({halt})"]] * (len(spots) - len(reviews))
        return reviews


def _reviewed(ctx, spot: dict) -> CallResult:
    work = f"{spot['file']}:{spot['line']}"
    pair = {**route(ctx, "pass", {}, {"work": work}), "json_schema": call_schema(KIND)}
    result, _ = routed_report(ctx, KIND, f"{KIND} {work}", _audit_inputs(spot), pair)
    return result


def _copied(top: str, copy: str) -> None:
    for p in _listed(top):
        os.makedirs(os.path.dirname(os.path.join(copy, p)), exist_ok=True)
        shutil.copy2(os.path.join(top, p), os.path.join(copy, p))


def _audit_inputs(spot: dict) -> list[str]:
    return [f"- Audit hotspot: `{spot['file']}:{spot['line']}` {spot['name']}",
            "- Measured findings:", *("  " + finding_line(x) for x in spot["findings"])]


def _pass_lines(result) -> list[str]:
    problem = report_problem(result, KIND)
    if problem:
        return [f"- {KIND}: not reviewed ({problem})"]
    return [_suggestion(x) for x in result.structured["findings"]]


def _suggestion(x):
    # a structured finding gives a null level or kind when it has none
    words = [w for w in (x.get("level"), x.get("kind")) if w]
    return f"- {KIND} suggestion: {' '.join([*words, 'line', str(x['line'])])}: {x['evidence']}"
