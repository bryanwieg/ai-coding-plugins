"""The practice settings: the repository's .phased-delivery/helpers.json merged with the plan's build.json.

Each file is optional: {helpers: [{name, rules, forbid: [regex], interface?: {where, shows},
exempt?: [glob]}], limits: {statements|nesting|branches|params|file_lines: int > 0},
premium_reviser?: bool, reference?: [glob]}. build.json's helpers override the registry's by name
and key, its limits by key; reference globs of both files apply: files the measurer never compares a
change against (duplicates and candidates), such as the old code a rewrite keeps beside it.
"""

import json
import os
import re

LIMIT_KEYS = ("statements", "nesting", "branches", "params", "file_lines")


def load_settings(top, plan_dir):
    """{helpers, limits, premium_reviser, reference, fail_level} merged; ValueError naming the file and key when invalid."""
    files = [read(os.path.join(top, ".phased-delivery", "helpers.json"))]
    if plan_dir is not None:
        files.append(read(os.path.join(plan_dir, "build.json")))
    helpers, limits, reference = {}, {}, []
    for found in files:
        for helper in found.get("helpers", []):
            helpers[helper["name"]] = {**helpers.get(helper["name"], {}), **helper}
        limits.update(found.get("limits", {}))
        reference += found.get("reference", [])
    return {"helpers": list(helpers.values()), "limits": limits,
            "reference": reference,
            "premium_reviser": next((f["premium_reviser"] for f in reversed(files) if "premium_reviser" in f), True),
            "fail_level": next((f["fail_level"] for f in reversed(files) if "fail_level" in f), "high")}


def read(path):
    """The checked settings of the file at path, {} without one."""
    if not os.path.isfile(path):
        return {}
    try:
        with open(path) as f:
            data = json.load(f)
    except ValueError as e:
        raise ValueError(f"{path}: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"{path}: not a JSON object")
    check_limits(path, data.get("limits", {}))
    helpers = data.get("helpers", [])
    if not isinstance(helpers, list):
        raise ValueError(f"{path}: helpers must be a list")
    for i, helper in enumerate(helpers):
        check_helper(f"{path}: helpers[{i}]", helper)
    if not is_strings(data.get("reference", [])):
        raise ValueError(f"{path}: reference must be a list of strings")
    if not isinstance(data.get("premium_reviser", True), bool):
        raise ValueError(f"{path}: premium_reviser must be true or false")
    if data.get("fail_level", "high") not in ("high", "medium"):
        raise ValueError(f"{path}: fail_level must be high or medium")
    return data


def check_limits(path, limits):
    if not isinstance(limits, dict):
        raise ValueError(f"{path}: limits must be an object")
    for key, value in limits.items():
        if key not in LIMIT_KEYS:
            raise ValueError(f"{path}: limits.{key} is not one of {', '.join(LIMIT_KEYS)}")
        if type(value) is not int or value <= 0:
            raise ValueError(f"{path}: limits.{key} must be an integer > 0")


def check_helper(where, helper):
    if not isinstance(helper, dict):
        raise ValueError(f"{where} must be an object")
    for key in ("name", "rules"):
        if not isinstance(helper.get(key), str) or not helper[key]:
            raise ValueError(f"{where}.{key} must be a non-empty string")
    if "forbid" not in helper:
        raise ValueError(f"{where}.forbid is missing")
    for key in ("forbid", "exempt"):
        if not is_strings(helper.get(key, [])):
            raise ValueError(f"{where}.{key} must be a list of strings")
    for pattern in helper["forbid"]:
        try:
            re.compile(pattern)
        except re.error as e:
            raise ValueError(f"{where}.forbid: {pattern!r} does not compile: {e}") from e
    interface = helper.get("interface", {"where": "", "shows": ""})
    if not isinstance(interface, dict) or not all(isinstance(interface.get(k), str) for k in ("where", "shows")):
        raise ValueError(f"{where}.interface must be an object with strings where and shows")


def is_strings(value):
    return isinstance(value, list) and all(isinstance(x, str) for x in value)
