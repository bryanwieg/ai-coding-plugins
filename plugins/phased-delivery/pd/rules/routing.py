"""The routing request of each role, the build call's token cap, and the weekly Fable arithmetic.

Pure: no file, process or clock access.
"""

import math

from pd.rules.load import needs_arg
from pd.rules.tiers import WEEK

ROLES = ("build", "fix", "review", "top", "pass", "prepare", "revise")
ROUTED_AS = {"fix": "build"}  # a fix is routed as a build of its stage
NEEDS_ROLES = ("build", "prepare", "revise")  # the roles routed by their needs
NO_NEEDS = {"coding": 0, "comprehension": 0, "context": 0, "thinking": 0}
CAP_TOKENS = {"pass": 400000, "review": 1000000, "top": 1000000}
BUILD_CAP = (150000, 1500000)
TOKENS_PER_PROMPT = 15  # 95th percentile of build tokens per prompt token and change size was 12.9
MIN_CAP_USD = 0.25
# Route options taken from a request, in this order; those not in KEEP_ZERO are left out when 0.
REQUEST_OPTIONS = (("up", "--up"), ("down", "--down"), ("premium_cap_usd", "--premium-cap-usd"),
                   ("prompt_tokens", "--prompt-tokens"), ("change_lines", "--change-lines"))
KEEP_ZERO = {"premium_cap_usd"}
STEP_KEYS = ("up", "down", "prompt_tokens", "change_lines")

WEEK_PERCENT = 50.0  # the plugin's own Fable calls may take at most half the week, as its record estimates them
FABLE_METER_LIMIT = 50.0  # Fable off at half the plan's own Fable week, Fable used anywhere counted
PACE_POINTS = 5.0  # Fable may run while the whole week is used no more than this many points over its elapsed share
PLANS_A_WEEK = 1.75 * 7
PLAN_PERCENT = WEEK_PERCENT / PLANS_A_WEEK
MIN_CALL_USD = 3.50  # one Fable medium review cost $3.61; room for less is none
START_RATES = {"percent_per_usd": 0.10, "fable_weight": 1.4}


def request(role: str, needs: dict, steps: dict, premium_cap: float) -> dict:
    """The route request for role (one of ROLES): the needs of its load (None for review, top and pass), steps up
    or down the ladder with the prompt tokens and change lines, the last builder's row ({model, effort}) when
    steps hold one, and the premium dollar cap from the weekly Fable record."""
    routed = ROUTED_AS.get(role, role)
    return {"role": routed, "needs": needs if routed in NEEDS_ROLES else None,
            **{k: steps.get(k, 0) for k in STEP_KEYS}, **({"last": steps["last"]} if "last" in steps else {}),
            "premium_cap_usd": premium_cap}


def route_args(role, needs, request):
    """select-models.py route's arguments for role, needs (None to leave them out) and request."""
    head = ["--role", role] + ([] if needs is None else ["--needs", needs_arg(needs)])
    return sum(([option, str(request[key])] for key, option in REQUEST_OPTIONS
                if key in request and (request[key] or key in KEEP_ZERO)), head)


def is_top(needs):
    """Whether a phase whose stages have these needs takes the top review instead of the standard one."""
    return any(min(n["coding"], n["comprehension"], n["context"]) == 2 or (n["coding"] == 2 and n["thinking"] >= 2)
               for n in needs)


def build_cap(request):
    tokens = TOKENS_PER_PROMPT * request.get("prompt_tokens", 0) * (1 + request.get("change_lines", 0) / 50)
    return int(min(BUILD_CAP[1], max(BUILD_CAP[0], tokens)))


def new_week(resets_at, rates):
    return {"resets_at": resets_at, "used": 0.0, "rates": dict(rates), "calls": []}


def current(record, resets_at, now):
    """The week's record at now: a new week once the stored one has reset, keeping its learned rates."""
    if record is None:
        return new_week(resets_at, START_RATES)
    if record["resets_at"] is None:
        return {**record, "resets_at": resets_at}
    if record["resets_at"] <= now:
        return new_week(resets_at, record["rates"])
    return record


def spent(record):
    """The week's percent the record's calls were charged: summed, so a stored total cannot drift from them."""
    return sum(c["percent"] for c in record["calls"])


def pace_room(week_used, resets_at, now):
    """The whole week's percent left before it runs PACE_POINTS over its elapsed share at now; None without a
    reading. Fable drains the whole week fast, so it runs only while the week is on pace."""
    if week_used is None or resets_at is None:
        return None
    elapsed = 100 * (1 - min(max((resets_at - now) / WEEK, 0.0), 1.0))
    return elapsed + PACE_POINTS - week_used


def room(record, plan, plan_phases, phase, pace=None):
    """The weekly percent a Fable call of the plan's phase may still take, under the week's pace room when known."""
    phase_used = sum(c["percent"] for c in record["calls"] if c["plan"] == plan and c["phase"] == phase)
    pace_left = math.inf if pace is None else pace
    left = min(WEEK_PERCENT - spent(record), PLAN_PERCENT / plan_phases - phase_used, pace_left)
    return max(0.0, left)


def percent_per_usd(record):
    return record["rates"]["percent_per_usd"] * record["rates"]["fable_weight"]


def cap_usd(record, room):
    dollars = room / percent_per_usd(record)
    return dollars if dollars >= MIN_CALL_USD else 0.0


def charged(record, call):
    """The record with call (its cost in dollars) charged in weekly percent."""
    percent = call["cost"] * percent_per_usd(record)
    return {**record, "used": spent(record) + percent, "calls": [*record["calls"], {**call, "percent": percent}]}


def off_reason(record, room, pace=None, fable=None):
    if fable is not None and fable >= FABLE_METER_LIMIT:
        return f"Fable week {fable:g}% used"
    if spent(record) >= WEEK_PERCENT:
        return "week share spent"
    if pace is not None and room >= pace:
        return "week ahead of pace"
    return "phase share spent" if room <= 0 else "room under one useful call"


def premium_cap(record, room, allow, pace=None, fable=None):
    """(the premium dollar cap, the feed's line saying why Fable is off or ''): Fable only with room, the week's
    pace room (pace) counted in room, and the Fable week's percent used (fable) under its limit, or allow."""
    if allow:
        return math.inf, ""
    cap = 0.0 if fable is not None and fable >= FABLE_METER_LIMIT else cap_usd(record, room)
    return cap, "" if cap else f"Fable off: {off_reason(record, room, pace, fable)}"
