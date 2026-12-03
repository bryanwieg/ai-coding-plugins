"""Pure helpers run-phase routes calls and charges Fable with: the prompt estimate, a stage's needs, a fix's
change lines, the top-phase test, the Fable dollar cap, the route arguments, the routed record and the charge."""

import json
import math
import os

import fable_week
import load
import usage_gate

# A fix's finding of size 'local' changes about this many lines.
LOCAL_FIX_LINES = 15
# Route options taken from a request, in this order; those not in KEEP_ZERO are left out when 0.
REQUEST_OPTIONS = (("up", "--up"), ("down", "--down"), ("premium_cap_usd", "--premium-cap-usd"),
                   ("prompt_tokens", "--prompt-tokens"), ("change_lines", "--change-lines"))
KEEP_ZERO = {"premium_cap_usd"}


def prompt_tokens(guide, inputs):
    with open(guide, encoding="utf-8") as f:
        text = f.read()
    return len(text + "\n".join(inputs)) // 4


def stage_load(brief, repo, base, prompt_tokens=None):
    dims = load.dimensions(brief, repo, base)
    return {"dims": dims, "needs": load.needs(dims, prompt_tokens)}


def fix_change_lines(dims, found):
    local = sum(LOCAL_FIX_LINES for f in found if f.get("size") == "local")
    return local + (dims["change_lines"] if any(f.get("size") != "local" for f in found) else 0)


def is_top(needs):
    return any(min(n["coding"], n["comprehension"], n["context"]) == 2 or (n["coding"] == 2 and n["thinking"] >= 2)
               for n in needs)


def fable_path():
    home = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(home, "phased-delivery", "fable-week.json")


def off_reason(record, room):
    if record["used"] >= fable_week.WEEK_PERCENT:
        return "week share spent"
    return "phase share spent" if room <= 0 else "room under one useful call"


def premium_cap(where, streams, allow):
    if allow:
        return math.inf, ""
    reading = usage_gate.newest(streams)
    week = reading[1].get("seven_day") if reading else None
    record = fable_week.load(fable_path(), week[1] if week else None)
    room = fable_week.room(record, where["plan"], where["plan_phases"], where["phase"])
    cap = fable_week.cap_usd(record, room)
    return cap, "" if cap else f"Fable off: {off_reason(record, room)}"


def where(plan_dir, pdir):
    """The plan and phase a Fable call is charged to: plans are told apart by the plan folder's absolute path."""
    return {"plan": os.path.realpath(plan_dir), "phase": os.path.basename(os.path.realpath(pdir))}


def premium_cap_for(plan_dir, pdir, work, allow):
    with open(os.path.join(plan_dir, "plan.json"), encoding="utf-8") as f:
        phases = len(json.load(f)["phases"])
    return premium_cap({**where(plan_dir, pdir), "plan_phases": phases}, usage_gate.recent_streams(work), allow)


def route_args(role, needs, request):
    head = ["--role", role] + ([] if needs is None else ["--needs", load.needs_arg(needs)])
    return sum(([option, str(request[key])] for key, option in REQUEST_OPTIONS
                if key in request and (request[key] or key in KEEP_ZERO)), head)


def routed_json(pair, stage_load):
    return json.dumps({"name": pair["name"], "needs": stage_load["needs"], "dims": stage_load["dims"]})


def charge(pair, cost, call):
    if not pair["premium"] or not isinstance(cost, (int, float)):
        return None
    return fable_week.charge(fable_path(), {**call, "model": pair["model"], "effort": pair["effort"], "cost": cost})
