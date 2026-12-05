"""JSON files as pd reads and writes them, and their validation.

Every save is indent 1 with a trailing newline. validate checks data against the plugin's JSON schemas
and gives plan-check's (field path, problem) pairs.
"""

import json
import re

TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None),
         "integer": int, "number": (int, float)}


def load_json(path: str) -> dict:
    """The JSON object in path; ValueError naming path and the JSON error."""
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError(f"{path}: {e}") from e


def json_object(line: str) -> dict | None:
    """The JSON object a line holds; None for a line of any other JSON or none."""
    try:
        parsed = json.loads(line)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def save_json(path: str, data: dict) -> None:
    """Write data to path as JSON with indent 1 and a trailing newline."""
    with open(path, "w") as f:
        json.dump(data, f, indent=1)
        f.write("\n")


def validate(data, schema: dict) -> list[tuple[str, str]]:
    """[(field path, problem)] of data against the JSON schema; empty when data is valid."""
    return _problems(data, schema, schema, "")


def _is_type(data, name):
    # a bool is an int in Python, not in JSON
    return isinstance(data, TYPES[name]) and (name == "boolean" or not isinstance(data, bool))


def _problems(data, schema, root, path):
    rule = root["definitions"][schema["$ref"].split("/")[-1]] if "$ref" in schema else schema
    t = rule.get("type")
    if t and not any(_is_type(data, name) for name in ([t] if isinstance(t, str) else t)):
        wanted = {"integer": "an integer"}.get(t, t) if isinstance(t, str) else " or ".join(t)
        return [(path, f"must be {wanted}, got {type(data).__name__}")]
    out = _value_problems(data, rule, path) + _shape_problems(data, rule, path)
    for key, value, sub in _children(data, rule):
        out += [(path, f"unknown field {key!r}")] if sub is False else _problems(value, sub, root, f"{path}/{key}")
    return out


def _value_problems(data, rule, path):
    out = []
    if _is_type(data, "number") and (data < rule.get("minimum", data) or data > rule.get("maximum", data)):
        out.append((path, f"{data} is outside {rule.get('minimum')}..{rule.get('maximum')}"))
    if "enum" in rule and data not in rule["enum"]:
        out.append((path, f"{data!r} is not one of {rule['enum']}"))
    if "pattern" in rule and isinstance(data, str) and not re.search(rule["pattern"], data):
        out.append((path, f"{data!r} does not match {rule['pattern']}"))
    return out


def _shape_problems(data, rule, path):
    if isinstance(data, dict):
        return [(path, f"missing {k!r}") for k in rule.get("required", []) if k not in data]
    if isinstance(data, list) and len(data) < rule.get("minItems", 0):
        return [(path, f"needs at least {rule['minItems']} items")]
    return []


def _children(data, rule):
    """(key, value, schema) of each child of data to check in order; schema False for a field the rule forbids."""
    if isinstance(data, list):
        return [(i, v, rule.get("items", {})) for i, v in enumerate(data)]
    if not isinstance(data, dict):
        return []
    props, extra = rule.get("properties", {}), rule.get("additionalProperties")
    fields = [(k, v, props[k] if k in props else extra) for k, v in data.items()]
    return [(k, v, sub) for k, v, sub in fields if sub is False or isinstance(sub, dict)]
