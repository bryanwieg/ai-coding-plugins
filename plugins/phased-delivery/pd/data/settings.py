"""The practice settings: the repository's .phased-delivery/helpers.json merged with the plan's build.json.

Each file is optional: {helpers: [{name, rules, forbid: [regex], interface?: {where, shows},
exempt?: [glob]}], limits: {statements|nesting|branches|params|file_lines: int > 0},
plan_limits?: {a key of PLAN_LIMITS: int > 0}, premium_reviser?: bool, driver_briefs?: bool,
reference?: [glob], check_rules?: [{files: glob, tests: path}],
linters?: [{files: glob, command: [str], level?: low|medium|high}]}. build.json's
helpers override the registry's by name and key, its limits by key; reference globs of both files apply:
files the measurer never compares a change against (duplicates), such as the old code a
rewrite keeps beside it. Only build.json's plan_limits count: the user approves them for one plan.
Both files' check_rules apply: a stage editing a path matching files (fnmatch,
`*` crosses `/`) needs a check naming tests. Both files' linters apply, build.json's entry replacing the
registry's with the same files; level defaults to medium.
"""

import itertools
import os
import re

from . import files

LIMIT_KEYS = ("statements", "nesting", "branches", "params", "returns", "file_lines")
PLAN_LIMITS = {"new_code_files": 8, "decisions": 16, "phase_new_code_files": 3, "phase_contracts": 14}


def load_settings(top: str, plan_dir: str | None) -> dict:
    """{helpers, limits, plan_limits, premium_reviser, driver_briefs, reference, fail_level, check_rules, linters} merged; ValueError naming the file and key when invalid."""
    found = [_read(os.path.join(top, ".phased-delivery", "helpers.json"))]
    plan_limits = {}
    if plan_dir is not None:
        path = os.path.join(plan_dir, "build.json")
        found.append(_read(path))
        plan_limits = found[-1].get("plan_limits", {})
        _check_limits(path, "plan_limits", plan_limits, PLAN_LIMITS)
    helpers, limits = {}, {}
    for settings in found:
        for helper in settings.get("helpers", []):
            helpers[helper["name"]] = {**helpers.get(helper["name"], {}), **helper}
        limits.update(settings.get("limits", {}))
    return {"helpers": list(helpers.values()), "limits": limits, "plan_limits": {**PLAN_LIMITS, **plan_limits},
            "reference": list(itertools.chain.from_iterable(f.get("reference", []) for f in found)),
            "check_rules": list(itertools.chain.from_iterable(f.get("check_rules", []) for f in found)),
            "linters": _merge_linters(found),
            "premium_reviser": next((f["premium_reviser"] for f in reversed(found) if "premium_reviser" in f), True),
            "driver_briefs": next((f["driver_briefs"] for f in reversed(found) if "driver_briefs" in f), True),
            "fail_level": next((f["fail_level"] for f in reversed(found) if "fail_level" in f), "high")}


def _merge_linters(found):
    """Every file's linters in order, each with a level; a registry entry is dropped when a later file has the same files."""
    merged, later = [], set()
    for settings in reversed(found):
        entries = settings.get("linters", [])
        merged = [{"level": "medium", **x} for x in entries if x["files"] not in later] + merged
        later |= {x["files"] for x in entries}
    return merged


def _read(path):
    """The checked settings of the file at path, {} without one."""
    if not os.path.isfile(path):
        return {}
    data = files.load_json(path)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: not a JSON object")
    _check_limits(path, "limits", data.get("limits", {}), LIMIT_KEYS)
    helpers = data.get("helpers", [])
    if not isinstance(helpers, list):
        raise ValueError(f"{path}: helpers must be a list")
    for i, helper in enumerate(helpers):
        _check_helper(f"{path}: helpers[{i}]", helper)
    _check_rules(path, data.get("check_rules", []))
    _check_linters(path, data.get("linters", []))
    if not _is_strings(data.get("reference", [])):
        raise ValueError(f"{path}: reference must be a list of strings")
    if not isinstance(data.get("premium_reviser", True), bool):
        raise ValueError(f"{path}: premium_reviser must be true or false")
    if not isinstance(data.get("driver_briefs", True), bool):
        raise ValueError(f"{path}: driver_briefs must be true or false")
    if data.get("fail_level", "high") not in ("high", "medium"):
        raise ValueError(f"{path}: fail_level must be high or medium")
    return data


def _check_limits(path, name, limits, keys):
    if not isinstance(limits, dict):
        raise ValueError(f"{path}: {name} must be an object")
    for key, value in limits.items():
        if key not in keys:
            raise ValueError(f"{path}: {name}.{key} is not one of {', '.join(keys)}")
        if type(value) is not int or value <= 0:
            raise ValueError(f"{path}: {name}.{key} must be an integer > 0")


def _check_rules(path, rules):
    if not isinstance(rules, list) or not all(
            isinstance(r, dict) and sorted(r) == ["files", "tests"] and _is_strings(list(r.values())) for r in rules):
        raise ValueError(f"{path}: check_rules must be a list of objects with strings files and tests")


def _check_linters(path, linters):
    if not isinstance(linters, list) or not all(isinstance(x, dict) for x in linters):
        raise ValueError(f"{path}: linters must be a list of objects")
    for i, linter in enumerate(linters):
        if not isinstance(linter.get("files"), str) or not _is_strings(linter.get("command")) \
                or not linter["command"]:
            raise ValueError(f"{path}: linters[{i}] needs a string files and a non-empty command list of strings")
        if linter.get("level", "medium") not in ("low", "medium", "high"):
            raise ValueError(f"{path}: linters[{i}].level must be low, medium or high")


def _check_helper(where, helper):
    if not isinstance(helper, dict):
        raise ValueError(f"{where} must be an object")
    for key in ("name", "rules"):
        if not isinstance(helper.get(key), str) or not helper[key]:
            raise ValueError(f"{where}.{key} must be a non-empty string")
    if "forbid" not in helper:
        raise ValueError(f"{where}.forbid is missing")
    for key in ("forbid", "exempt"):
        if not _is_strings(helper.get(key, [])):
            raise ValueError(f"{where}.{key} must be a list of strings")
    _check_patterns(where, helper["forbid"])
    interface = helper.get("interface", {"where": "", "shows": ""})
    if not isinstance(interface, dict) or not all(isinstance(interface.get(k), str) for k in ("where", "shows")):
        raise ValueError(f"{where}.interface must be an object with strings where and shows")


def _check_patterns(where, patterns):
    for pattern in patterns:
        try:
            re.compile(pattern)
        except re.error as e:
            raise ValueError(f"{where}.forbid: {pattern!r} does not compile: {e}") from e


def _is_strings(value):
    return isinstance(value, list) and all(isinstance(x, str) for x in value)
