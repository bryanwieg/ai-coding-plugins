"""The repository audit: every listed non-test file measured as new, its hotspots ranked and, with the
offered models, reviewed by the structure pass."""

import itertools
import os
import shutil
import tempfile
from functools import partial
from types import SimpleNamespace

from pd.data.files import validate
from pd.data.plan import call_schema, is_test
from pd.effects.models import CallResult, Models
from pd.effects.system import Clock, Git, Runner
from pd.effects.usage import tool_refusal
from pd.measure import git, measure
from pd.measure.helper_candidates import helper_candidates
from pd.measure.lint import linted_by
from pd.measure.text import text_of
from pd.render.audit import finding_line
from pd.rules.load import is_code
from pd.services.calls import call_folder, call_limits, reroute, route
from pd.services.models import Routing
from pd.services.planner_call import undone
from pd.services.run_context import Halt
from pd.services.tools import RunTools

WEIGHTS = {"low": 1, "medium": 3, "high": 9}
# Every first import of a third-party package would be an outside_import: nothing is added in an audit.
DROPPED_METRICS = {"outside_import"}
KIND = "structure"  # the one reviewer pass of an audit


def audit(top: str, settings: dict, hotspots: int, offered: tuple[str, str] | None) -> dict:
    """{findings, not_measured, hotspots, reviews, candidates}: reviews only with offered, the paths of the
    available file and the models table, one list of lines per hotspot."""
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


def _review(top: str, spots: list[dict], offered: tuple[str, str]) -> list[list[str]]:
    """Per hotspot, the lines of its structure pass, run in one temporary copy of top's listed files, a git repository;
    once no tool is left and none has a time it returns at, or the copy cannot be captured or put back after a pass, the
    lines of the hotspots left say so."""
    with tempfile.TemporaryDirectory(prefix="audit-") as tmp:
        copy = os.path.join(tmp, "repo")
        git(tmp, "init", "-q", copy)  # codex exec refuses a folder outside a git repository
        _copied(top, copy)
        ctx = _context(tmp, copy, offered)
        reviews = []
        try:
            for spot in spots:
                reviews.append(_pass_lines(_reviewed(ctx, spot)))
        except Halt as halt:
            if halt.reason != "no-tool" and not halt.final:
                raise
            reviews += [[f"- {KIND}: not reviewed ({halt})"]] * (len(spots) - len(reviews))
        return reviews


def _context(tmp: str, copy: str, offered: tuple[str, str]) -> SimpleNamespace:
    """What route, reroute and the calls read of a run's context, for reviews of copy with their files in tmp."""
    available, table = offered
    plan = os.path.join(tmp, "plan")  # apart from copy, whose baseline counts the plan folder's files too
    os.makedirs(plan)
    held = os.path.join(plan, "models-available.json")  # the name route reads in the plan folder
    shutil.copyfile(available, held)
    work = os.path.join(tmp, "calls")
    os.makedirs(work)
    clock = Clock()
    runner, tools = Runner(clock), RunTools(held, table, work, clock)
    tools.fix_file, tools.fix_picks = available, False  # held is deleted with the audit, and it takes no models.md
    return SimpleNamespace(plan_dir=plan, work=work, clock=clock, git=Git(copy, runner),
                           models=Models(runner, clock, copy), tools=tools,
                           routing=Routing(plan, plan, table, False, work, tools))


def _reviewed(ctx, spot: dict) -> CallResult:
    """The result of spot's structure pass, run again on the tool the choice gives after each refusal, each pass's
    changes to the copy undone."""
    work = f"{spot['file']}:{spot['line']}"
    pair = {**route(ctx, "pass", {}, {"work": work}), "json_schema": call_schema(KIND)}
    while True:
        folder = call_folder(ctx.work, KIND)
        os.makedirs(folder)
        result, _ = undone(ctx, partial(ctx.models.call, KIND, _pass_inputs(spot), None, pair, folder, call_limits()))
        refusal = tool_refusal(pair["tool"], result.exit, folder)
        if refusal is None:
            return result
        pair = reroute(ctx, f"{KIND} {work}", pair, refusal)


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
