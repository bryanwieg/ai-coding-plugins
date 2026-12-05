#!/usr/bin/env python3
"""Route calls by role and needs, and write models.md, from the routing table.

Usage:
  select-models.py AVAILABLE.json [--table routing-table.json]
                   [--observed observed-levels.json] [--out models.md]
  select-models.py check MODELS_MD [--table routing-table.json]
  select-models.py route AVAILABLE.json --role build|pass|review|top
                   [--needs coding:N,comprehension:N,context:N,thinking:N]
                   [--down N | --up N] [--premium-cap-usd USD]
                   [--prompt-tokens N] [--change-lines N]
                   [--table routing-table.json] [--observed observed-levels.json]

AVAILABLE.json is written by the planning agent from what the running tool
offers now:

  {
    "tool": "codex",                      # or "claude-code"
    "tool_version": "0.165.0",
    "looked_up_from": "codex debug models",
    "subagent_model_choice": "user-only", # or "allowed"
    "opted_in": false,
    "opt_in_where": "",
    "session_model": "gpt-6.1-sol",      # required when user-only and not opted in
    "models": [
      {"id": "gpt-6.1-sol", "efforts": ["low", "medium", "high", "max"],
       "match": "GPT-6.1 Sol"}            # optional: exact table model name
    ]
  }

The table defaults to the plugin's routing-table.json and is used at any age;
observed levels default to the assessments folder's observed-levels.json and
are used when the file exists. Exit codes: 0 written; 2 bad input; 3 table
missing (use the fallback in model-selection.md); 4 no candidate.

`check` compares the Table line of a models.md with the table's fingerprint
and the observed levels. Exit codes: 0 current; 1 differs or no Table line
(rerun the selector); 3 table missing.

`route` prints one JSON line with router.py's pick among the offered
candidates: {model, effort, name, premium, levels, needs, cap_tokens,
cap_usd, why}. Exit codes: 0 printed; 2 bad input; 3 table missing; 4 the
table offers no candidate.
"""

import argparse
import hashlib
import importlib
import json
import os
import re
import sys

import router

# Thinking levels from least to most.
EFFORT_ORDER = ["minimal", "low", "medium", "high", "xhigh", "max", "ultra"]
# Thinking is capped at high for every candidate and role: higher levels sprawl and loop in real builds.
THINKING_CAP = "high"
DEFAULT_EFFORT = "default"  # report row without a thinking-level suffix
NEEDS_FORM = "coding:N,comprehension:N,context:N,thinking:N"
UNIFORM_NEEDS = (0, 1, 2)

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TABLE = os.path.join(HERE, "..", "routing-table.json")


def default_observed():
    home = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(home, "phased-delivery", "assessments", "observed-levels.json")


def normalize(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def normalize_effort(effort):
    return re.sub(r"[^a-z0-9]+", "", effort.lower()) if effort else DEFAULT_EFFORT


def usage_error(message=""):
    print(f"{message}{__doc__}", file=sys.stderr)
    raise SystemExit(2)


def parse_args(argv):
    if len(argv) < 2 or argv[1].startswith("-"):
        usage_error()
    options = {"available": argv[1], "table": DEFAULT_TABLE, "observed": default_observed(), "out": None}
    rest = argv[2:]
    if len(rest) % 2:
        usage_error()
    for flag, value in zip(rest[::2], rest[1::2]):
        key = flag.lstrip("-")
        if key not in options or key == "available":
            usage_error(f"unknown option {flag}\n")
        options[key] = value
    return options


def load_table(path):
    """The routing table, or None after saying on stderr that it is missing. Exits 2 when it is malformed."""
    if not os.path.exists(path):
        print(f"routing table not found: {path}; use the fallback in model-selection.md", file=sys.stderr)
        return None
    try:
        return router.load_table(path)
    except ValueError as error:
        print(f"bad routing table: {error}", file=sys.stderr)
        raise SystemExit(2)


def model_locked(available):
    """True when subagents must inherit the session model."""
    return (available.get("subagent_model_choice") != "allowed"
            and not available.get("opted_in"))


def match_model(entry, bases):
    """Return (report base name, how matched) or (None, reason)."""
    if entry.get("match"):
        name = entry["match"]
        return (name, "explicit") if name in bases else (None, f"explicit match '{name}' not in report")
    wanted = normalize(entry["id"])
    exact = [b for b in bases if normalize(b) == wanted]
    if len(exact) == 1:
        return exact[0], "exact name"
    tokens = set(wanted.split("-"))
    partial = [b for b in bases if tokens <= set(normalize(b).split("-"))]
    if not partial:
        return None, "no report model matches the name"
    # A short name may only pick the newest version of one model family
    # ("opus" -> newest Opus); names spanning families are ambiguous.
    families = {tuple(t for t in normalize(b).split("-") if not t.isdigit()) for b in partial}
    if len(families) > 1:
        return None, "ambiguous: " + ", ".join(sorted(partial)) + "; add an explicit match"
    newest = max(bases[b]["released"] or "" for b in partial)
    latest = [b for b in partial if (bases[b]["released"] or "") == newest]
    if len(latest) > 1:
        return None, "ambiguous: " + ", ".join(sorted(latest)) + "; add an explicit match"
    return latest[0], "alias: newest release containing the name"


def effort_denial(effort, ceiling):
    """Reason a thinking level is denied under the ceiling, or None if allowed."""
    if ceiling is None or effort == DEFAULT_EFFORT:
        return None
    if effort not in EFFORT_ORDER:
        return f"denied: unknown level, cannot confirm it is at or below {ceiling}"
    if EFFORT_ORDER.index(effort) > EFFORT_ORDER.index(ceiling):
        return f"denied: above this model's {ceiling} ceiling"
    return None


def build_candidates(available, table):
    rows_by_base = {}
    for row in table["candidates"]:
        rows_by_base.setdefault(row["model"], []).append(row)
    bases = {name: {"released": max((r["released"] or "") for r in rows)}
             for name, rows in rows_by_base.items()}
    candidates, excluded, matches = [], [], []
    for entry in available["models"]:
        base, how = match_model(entry, bases)
        matches.append((entry["id"], base, how))
        offered = {normalize_effort(e) for e in entry.get("efforts", [])} | {DEFAULT_EFFORT}
        if base is None:
            excluded.append((entry["id"], "*", how))
            continue
        for row in rows_by_base[base]:
            effort = row["effort"]
            if effort not in offered:
                excluded.append((entry["id"], effort, "benchmarked but not offered by the tool"))
            elif effort_denial(effort, THINKING_CAP):
                excluded.append((entry["id"], effort, effort_denial(effort, THINKING_CAP)))
            else:
                candidates.append({"tool_model": entry["id"], "effort": effort,
                                   "label": f"{entry['id']} at {effort}", "row": row})
        benchmarked = {r["effort"] for r in rows_by_base[base]}
        for effort in sorted(offered - benchmarked - {DEFAULT_EFFORT}):
            reason = effort_denial(effort, THINKING_CAP) or "offered but not benchmarked"
            excluded.append((entry["id"], effort, reason))
    return candidates, excluded, matches


def load_offered(available_path, table_path):
    """(available, table, candidates, excluded, matches) after matching,
    the thinking cap and the model lock. Exits 2 on a bad available file and
    3 when the table is missing."""
    try:
        with open(available_path) as source:
            available = json.load(source)
        if not isinstance(available, dict) or not available.get("models") \
                or not available.get("tool"):
            raise ValueError("needs 'tool' and a non-empty 'models' list")
    except (OSError, ValueError) as error:
        print(f"bad available file: {error}", file=sys.stderr)
        raise SystemExit(2)
    table = load_table(table_path)
    if table is None:
        raise SystemExit(3)
    candidates, excluded, matches = build_candidates(available, table)
    if not model_locked(available):
        return available, table, candidates, excluded, matches
    session = available.get("session_model")
    if not session:
        print("bad available file: subagents inherit the session model here, so"
              " 'session_model' is required", file=sys.stderr)
        raise SystemExit(2)
    locked_out = [(c["tool_model"], c["effort"],
                   "model choice not allowed: subagents inherit the session model")
                  for c in candidates if c["tool_model"] != session]
    return (available, table, [c for c in candidates if c["tool_model"] == session],
            excluded + locked_out, matches)


def unrouted(candidates):
    """Why the router never picks an offered candidate, or leaves it out of roles needing a missing value."""
    reasons = []
    for c in candidates:
        row = c["row"]
        missing = [k for k in ("coding", "intelligence") if row["levels"][k] is None]
        if row["cost_rel"] is None or row["time_rel"] is None:
            reasons.append((c["tool_model"], c["effort"], "no relative cost or time: never routed"))
        elif not router.eligible(row):
            reasons.append((c["tool_model"], c["effort"], "above its model's pick ceiling: never routed"))
        elif missing:
            reasons.append((c["tool_model"], c["effort"], f"no {' or '.join(missing)} level: not routed to "
                            "roles that need it"))
    return reasons


def observed_part(observed):
    if not observed:
        return "none"
    text = json.dumps(observed.get("candidates", {}), sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def table_line(table, observed):
    return f"Table: {table['fingerprint']} observed {observed_part(observed)}"


def tool_pick(candidates, picked):
    return next(c for c in candidates
                if c["row"]["model"] == picked["model"] and c["row"]["effort"] == picked["effort"])


def pick_line(candidates, label, role_needs, observed):
    role, needs = role_needs
    try:
        picked = router.route([c["row"] for c in candidates], role, needs, {}, observed)
    except ValueError as error:
        return f"| {label} | none | | {error} |"
    c = tool_pick(candidates, picked)
    return f"| {label} | {c['tool_model']} | {c['effort']} | {picked['name']} |"


def pick_lines(candidates, observed):
    rows = [(f"build, needs {n}", ("build", {**dict.fromkeys(router.NEEDS, n), "thinking": 0}))
            for n in UNIFORM_NEEDS]
    rows += [(role, (role, router.PASS_NEEDS)) for role in ("pass", "review", "top")]
    return ["| Role | Model | Effort | Table row |", "| --- | --- | --- | --- |"] + [
        pick_line(candidates, label, role_needs, observed) for label, role_needs in rows]


def candidate_lines(candidates, observed):
    def line(c):
        row = c["row"]
        lv = router.levels_of(row, observed)
        levels = ", ".join(f"{k} {lv[k]}" for k in router.PROPERTIES)
        return f"- {c['label']} ({row['name']}): {levels}; cost {row['cost_rel']}x, time {row['time_rel']}x"
    return [line(c) for c in sorted(candidates, key=lambda c: (c["row"]["cost_rel"] is None, c["row"]["cost_rel"]))]


def opt_in_note(available):
    if available.get("subagent_model_choice") == "allowed":
        return ""
    where = f", {available['opt_in_where']}" if available.get("opt_in_where") else ""
    return f" (opted in: {'yes' if available.get('opted_in') else 'no'}{where})"


def render(available, table, observed, offered):
    candidates, excluded, matches = offered
    lines = [
        "# Models",
        "",
        "Generated by `scripts/select-models.py` from `models-available.json` and",
        "the plugin's `routing-table.json`; rerun it rather than editing this file.",
        "",
        f"Looked up: {available.get('tool')} {available.get('tool_version', '')}, "
        f"from {available.get('looked_up_from', 'unspecified')}",
        f"{table_line(table, observed)} (data checked {table['checked']}); {table.get('attribution', '')}",
        f"Subagent model choice: {available.get('subagent_model_choice', 'unspecified')}{opt_in_note(available)}",
        *([f"Subagents inherit the session model ({available.get('session_model')}); "
           "routing chooses only its thinking level."] if model_locked(available) else []),
        f"Thinking capped at {THINKING_CAP}; premium candidates left out below (no premium cap here)",
        "",
        *pick_lines(candidates, observed),
    ]
    lines += ["", "Matches (tool model -> table model):"]
    lines += [f"- {tool} -> {base or 'none'} ({how})" for tool, base, how in matches]
    lines += ["", "Candidates (levels; cost and time relative to the cheapest and fastest):"]
    lines += candidate_lines(candidates, observed)
    lines += ["", "Excluded:"]
    lines += [f"- {model} at {effort}: {reason}" for model, effort, reason in excluded] or ["- none"]
    return "\n".join(lines) + "\n"


def check_main(args):
    if len(args) not in (1, 3) or args[1:2] not in ([], ["--table"]):
        usage_error()
    table = load_table(args[2] if len(args) == 3 else DEFAULT_TABLE)
    if table is None:
        return 3
    current = table_line(table, router.load_observed(default_observed()))
    with open(args[0]) as source:
        recorded = re.search(r"^Table: \S+ observed \S+", source.read(), re.MULTILINE)
    if recorded and recorded.group(0) == current:
        print(f"{args[0]} is current")
        return 0
    print(f"{args[0]} does not match {current}; rerun the selector")
    return 1


def parse_needs(text):
    parts = dict(p.split(":", 1) for p in text.split(",") if ":" in p)
    if sorted(parts) != sorted([*router.NEEDS, "thinking"]) or not all(v.isdigit() for v in parts.values()):
        raise argparse.ArgumentTypeError(f"expected {NEEDS_FORM}, got {text!r}")
    return {k: int(v) for k, v in parts.items()}


def steps_count(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def route_main(args):
    parser = argparse.ArgumentParser(prog="select-models.py route")
    parser.add_argument("available")
    parser.add_argument("--role", required=True, choices=("build", "pass", "review", "top"))
    parser.add_argument("--needs", type=parse_needs, default=parse_needs(NEEDS_FORM.replace("N", "0")))
    steps = parser.add_mutually_exclusive_group()
    steps.add_argument("--down", type=steps_count, default=0)
    steps.add_argument("--up", type=steps_count, default=0)
    parser.add_argument("--premium-cap-usd", type=float, default=0.0)
    parser.add_argument("--prompt-tokens", type=steps_count, default=0)
    parser.add_argument("--change-lines", type=steps_count, default=0)
    parser.add_argument("--table", default=DEFAULT_TABLE)
    parser.add_argument("--observed", default=default_observed())
    o = parser.parse_args(args)
    candidates = load_offered(o.available, o.table)[2]
    request = {"up": o.up, "down": o.down, "premium_cap_usd": o.premium_cap_usd,
               "prompt_tokens": o.prompt_tokens, "change_lines": o.change_lines}
    try:
        picked = router.route([c["row"] for c in candidates], o.role, o.needs, request,
                              router.load_observed(o.observed))
    except ValueError as error:
        print(error, file=sys.stderr)
        return 4
    print(json.dumps({**{k: picked[k] for k in ("name", "premium", "levels", "needs", "cap_tokens", "cap_usd",
                                                "why")},
                      "model": tool_pick(candidates, picked)["tool_model"], "effort": picked["effort"]}))
    return 0


def main(argv):
    if argv[1:2] == ["route"]:
        return route_main(argv[2:])
    if argv[1:2] == ["check"]:
        return check_main(argv[2:])
    options = parse_args(argv)
    available, table, candidates, excluded, matches = load_offered(options["available"], options["table"])
    excluded += unrouted(candidates)
    if not candidates:
        print("no selectable candidate; see the exclusions below", file=sys.stderr)
        for model, effort, reason in excluded:
            print(f"- {model} at {effort}: {reason}", file=sys.stderr)
        return 4
    text = render(available, table, router.load_observed(options["observed"]), (candidates, excluded, matches))
    if options["out"]:
        with open(options["out"], "w") as out:
            out.write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":  # the command runs pd; old scripts still load the module body
    sys.exit(importlib.import_module("pd_command").run("select_models", sys.argv[1:]))
