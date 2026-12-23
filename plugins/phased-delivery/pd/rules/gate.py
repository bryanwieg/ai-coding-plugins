"""The gate's decisions: which changed paths fall outside a stage, an attempt's result, whether a pair may
try a stage again, the premium spend, whether a builder's checks may be reused, which stage made a commit and a
stage commit's usage lines. Pure functions of records and paths."""
import ast
import itertools
import re

from pd.data.plan import is_test
from pd.measure.python_items import defs
from pd.rules.case_limit import added_cases, case_refusal

TEST_DEF = re.compile(r"^[ \t]*(?:async[ \t]+)?def[ \t]+(test_\w+)|^func[ \t]+(Test\w+)", re.MULTILINE)


def is_cache(path: str) -> bool:
    """Whether path is a Python or pytest cache file, which neither the gate nor the baseline counts as a change."""
    parts = path.split("/")
    return "__pycache__" in parts or ".pytest_cache" in parts or path.endswith(".pyc")


def _in_dir(path: str, directory: str) -> bool:
    return directory == "." or (path + "/").startswith(directory + "/")


def scope(changed: list[str], brief: dict, fix: bool, fix_tests: list[str], plan_rel: str) -> tuple[list[str], list[str]]:
    """(outside, tests_outside): the changed paths the stage may not touch, and the test paths among them
    a fix with fix_tests, the test paths it may change outside brief, takes instead; caches and the plan folder at plan_rel are never outside."""
    allowed = {f["path"] for f in brief["files"]}
    outside = [p for p in changed if p not in allowed and not is_cache(p) and not _in_dir(p, plan_rel)]
    tests = [p for p in outside if p in fix_tests] if fix and fix_tests else []
    return [p for p in outside if p not in tests], tests


def added_tests(texts: dict[str, tuple[str, str]]) -> list[str]:
    """The qualified selector of each test function the change of the test files texts ({path: (old, new)}) adds: a
    definition moved to another file under its qualified name is not added."""
    old = _defined({p: before for p, (before, _) in texts.items()})
    new = _defined({p: after for p, (_, after) in texts.items()})
    return sorted(added_cases(old, new))


def _defined(texts):
    """{selector: [selector]} of the test functions of texts ({path: text}), one case each, as added_cases takes them."""
    selectors = itertools.chain.from_iterable(_selectors(p, t) for p, t in texts.items())
    return {sel: [sel] for sel in selectors}


def _selectors(path, text):
    """The selectors of the test functions path's text defines; none for Python that does not parse."""
    if not path.endswith(".py"):
        return [f"{path}::{a or b}" for a, b in TEST_DEF.findall(text)]
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    return [f"{path}::{q.replace('.', '::')}" for q, node in defs(tree.body, "")
            if not isinstance(node, ast.ClassDef) and node.name.startswith("test_")]


def outside_folder(cases: dict, folder: str) -> dict:
    """cases, by selector, without the tests under folder."""
    return {sel: held for sel, held in cases.items() if not _in_dir(sel, folder)}


def call_cases(old: dict[str, list[str]], new: dict[str, list[str]], plan_rel: str) -> dict[str, int]:
    """Selector to the number of cases a call added, from the counts before and after it; the plan folder at plan_rel
    left out."""
    grown = added_cases(outside_folder(old, plan_rel), outside_folder(new, plan_rel))
    return {sel: now - was for sel, (was, now) in grown.items()}


def refused_cases(role: str, brief: dict, added: dict[str, int]) -> str:
    """The case-refusal line of the added cases role may not add to brief's stage, else empty: a builder of a `tests`
    stage only cases of the tests the brief writes, any other call none."""
    if role != "builder" or brief.get("kind") != "tests":
        return case_refusal(role, 0, added)
    listed = {t["test"].strip("`") for t in brief["tests"] if t["action"] == "writes"}
    return case_refusal("an unlisted test", 0, {sel: n for sel, n in added.items() if sel not in listed})


def barred(kind: str | None, changed: list[str], refused: str) -> str:
    """The why of the changes a stage of kind may not make, else empty: a `tests` stage's changed non-test paths, then
    refused, the refusal of the added cases."""
    others = [p for p in changed if not is_test(p)] if kind == "tests" else []
    return f"changes non-test files: {', '.join(others)}" if others else refused


def verdict(exit: int, checks: list[dict], measured: list[dict], outside: list[str],
            barred: str = "") -> tuple[str, str]:
    """(result, why) of an attempt: stopped on build exit 8, error on another non-zero exit, failed on
    outside paths, barred's why when not empty, a failed check or a high measured finding, else accepted."""
    return next((result, why) for hit, result, why in (
        (exit == 8, "stopped", "budget reached"),
        (exit != 0, "error", f"build exit {exit}"),
        (bool(outside), "failed", f"changed files outside the stage: {', '.join(outside)}"),
        (bool(barred), "failed", barred),
        (any(c["exit"] for c in checks), "failed", "check failed"),
        (any(f["level"] == "high" for f in measured), "failed", "measured"),
        (True, "accepted", "")) if hit)


TRIES = 3  # tries on one pick before one step up: a planning layer's, a build's and a review fix's
FAILED = ("failed", "rejected")


def can_try(attempts: list[dict], model: str, effort: str, revision: int) -> dict | None:
    """The last attempt of a pair that is used up at revision, by TRIES failed or rejected attempts or by one that was
    accepted or stopped, or None when the pair may try; an error or blocked attempt counts for nothing."""
    tried = [x for x in attempts if (x["model"], x["effort"], x["revision"]) == (model, effort, revision)
             and x["result"] not in ("error", "blocked")]
    used = len(tried) >= TRIES or any(x["result"] not in FAILED for x in tried)
    return tried[-1] if used else None


def spend(spent: list[dict]) -> float:
    """The premium spend of runs and attempts: each premium one's cost, or its cap when the cost is unknown."""
    return sum((x["cost"] if x["cost"] is not None else x["cap"] or 0) for x in spent if x["premium"])


def reused(run: dict, stage: str, commands: list[str], fingerprint: str) -> list[dict]:
    """The checks of a builder's run, tails cleared, when they are the stage's commands, all passed and the
    tree's fingerprint is unchanged; else []."""
    checks = run.get("checks", [])
    matches = (run.get("stage") == stage and [c.get("cmd") for c in checks] == commands
               and all(c.get("exit") == 0 for c in checks) and run.get("fingerprint") == fingerprint)
    return [{**c, "tail": ""} for c in checks] if matches else []


def carried_by(stages: dict[str, dict], commit: str) -> str | None:
    """The stage one of whose attempts carries commit, which an attempt holds short, or None."""
    for sid, s in stages.items():
        if any(x["commit"] and commit.startswith(x["commit"]) for x in s["record"].get("attempts", [])):
            return sid
    return None


def usage_trailers(x: dict) -> list[str]:
    """The stage commit's usage trailers for its accepted attempt x."""
    return [f"Tokens: {_count(x['tokens'])}", f"Cost: {_amount(x['cost'])}", f"Tool-Calls: {_count(x['tool_calls'])}",
            f"Seconds: {_count(x.get('seconds'))}", f"Beyond-Pack: {_count(x.get('beyond_pack'))}",
            f"Test-Runs: {_count(x.get('test_runs'))}", f"Output-Tokens: {_count(x.get('output_tokens'))}",
            f"Model-Seconds: {_count(x.get('model_seconds'))}"]


def earlier_line(y: dict) -> str:
    """The stage commit's trailer for its earlier, not accepted attempt y."""
    return f"Earlier-Attempt: {y['model']} {y['effort']} {_count(y['tokens'])} {y.get('seconds', '?')}s " \
        f"{' '.join(y['why'].split())}"


def _amount(x):
    return "unknown" if x is None else f"{x:.2f}"


def _count(x):
    return "unknown" if x is None else str(int(x))
