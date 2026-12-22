"""Strict schema conversion and removal of added nulls."""

from pd.data.files import validate


def strict_schema(schema: dict) -> dict:
    """schema with every property of every object required, each one that was optional also allowing null."""
    return _strict(schema, schema.get("definitions", {}))


def without_added_nulls(answer, schema: dict):
    """answer less each null that only the strict form of schema allows; a null the original schema allows stays."""
    return _cleaned(answer, schema, schema.get("definitions", {}))


def _strict(rule, defs):
    out = dict(rule)
    for key in ("items", "additionalProperties"):
        if isinstance(rule.get(key), dict):
            out[key] = _strict(rule[key], defs)
    if "definitions" in rule:
        out["definitions"] = {name: _strict(sub, defs) for name, sub in rule["definitions"].items()}
    if "properties" in rule:
        required = rule.get("required", [])
        props = {name: _strict(sub, defs) for name, sub in rule["properties"].items()}
        optional = {name: _nullable(sub, defs) for name, sub in props.items() if name not in required}
        out["properties"] = {**props, **optional}
        out["required"] = list(props)
    return out


def _allows_null(rule, defs):
    return not validate(None, {**rule, "definitions": defs})


def _nullable(rule, defs):
    if _allows_null(rule, defs):
        return rule
    if "$ref" in rule:
        return {"anyOf": [rule, {"type": "null"}]}
    out = dict(rule)
    if "type" in rule:
        kinds = rule["type"]
        out["type"] = [*([kinds] if isinstance(kinds, str) else kinds), "null"]
    if "enum" in rule and None not in rule["enum"]:
        out["enum"] = [*rule["enum"], None]
    return out


def _cleaned(value, schema, defs):
    rule = defs[schema["$ref"].split("/")[-1]] if "$ref" in schema else schema
    if isinstance(value, list):
        return [_cleaned(item, rule.get("items", {}), defs) for item in value]
    if not isinstance(value, dict):
        return value
    props, required = rule.get("properties", {}), rule.get("required", [])
    extra = rule.get("additionalProperties")
    out = {}
    for name, child in value.items():
        if child is None and name in props and name not in required and not _allows_null(props[name], defs):
            continue
        sub = props.get(name, extra)
        out[name] = _cleaned(child, sub if isinstance(sub, dict) else {}, defs)
    return out
