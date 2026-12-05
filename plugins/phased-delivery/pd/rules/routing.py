"""The routing request of each role, the router's choice of a candidate, and the weekly Fable arithmetic.

Pure: no file, process or clock access. A candidate's coding level comes from the routing table; its
comprehension and context levels are its intelligence level until observed levels replace them. Levels run
-1 to 2, null meets no need.
"""

import math

from pd.rules.load import needs_arg

ROLES = ("build", "fix", "review", "top", "pass", "prepare", "revise")
ROUTED_AS = {"fix": "build"}  # a fix is routed as a build of its stage
NEEDS_ROLES = ("build", "prepare", "revise")  # the roles routed by their needs
EFFORTS = ("low", "medium", "high")  # thinking is capped at high: levels above it never qualify
PICK_CEILING = {"Fable": "medium"}  # premium models are picked at this thinking level at most
NEEDS = ("coding", "comprehension", "context")
PROPERTIES = ("coding", "intelligence", "comprehension", "context")
FAILURE_RATE = (0.25, 0.4, 0.6)  # by the highest need
TIME_RATIO = 1.5
NO_NEEDS = {"coding": 0, "comprehension": 0, "context": 0, "thinking": 0}
PASS_NEEDS = {"coding": 1, "comprehension": 1, "context": 1, "thinking": 0}
CAP_TOKENS = {"pass": 400000, "review": 1000000, "top": 1000000}
BUILD_CAP = (150000, 1500000)
TOKENS_PER_PROMPT = 15  # 95th percentile of build tokens per prompt token and change size was 12.9
MIN_CAP_USD = 0.25
# Route options taken from a request, in this order; those not in KEEP_ZERO are left out when 0.
REQUEST_OPTIONS = (("up", "--up"), ("down", "--down"), ("premium_cap_usd", "--premium-cap-usd"),
                   ("prompt_tokens", "--prompt-tokens"), ("change_lines", "--change-lines"))
KEEP_ZERO = {"premium_cap_usd"}
STEP_KEYS = ("up", "down", "prompt_tokens", "change_lines")

WEEK_PERCENT = 50.0  # Fable may use at most half the week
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


def level(value):
    return -2 if value is None else value


def coding_rank(c):
    return math.inf if c["ranks"]["coding"] is None else c["ranks"]["coding"]


def cost(c):
    return c["cost_rel"]


def eligible(c):
    ceiling = next((e for m, e in PICK_CEILING.items() if m in c["model"]), "high")
    return (c["effort"] in EFFORTS[:EFFORTS.index(ceiling) + 1]
            and c["cost_rel"] is not None and c["time_rel"] is not None)


def levels_of(c, observed):
    seen = observed.get("candidates", {}).get(f"{c['model']} {c['effort'].lower()}", {})
    intelligence = c["levels"]["intelligence"]
    return {"coding": c["levels"]["coding"], "intelligence": intelligence,
            "comprehension": seen.get("comprehension", intelligence), "context": seen.get("context", intelligence)}


def meets(c, needs, k):
    return c["lv"][k] is not None and c["lv"][k] >= needs[k]


def qualifies(c, needs):
    met = all(meets(c, needs, k) for k in NEEDS)
    # below coding level 1 only the lightest stages may try it
    return met and (c["lv"]["coding"] >= 1 or not any(needs.values()))


def dominates(d, c):
    at_least = all(level(d["lv"][k]) >= level(c["lv"][k]) for k in PROPERTIES)
    better = d["cost_rel"] < c["cost_rel"] or any(level(d["lv"][k]) > level(c["lv"][k]) for k in PROPERTIES)
    return at_least and d["cost_rel"] <= c["cost_rel"] and better


def undominated(pool):
    return [c for c in pool if not any(dominates(d, c) for d in pool)]


def higher(c, pool):
    """The cheapest of pool with a higher coding level than c, or None."""
    return min((d for d in pool if level(d["lv"]["coding"]) > level(c["lv"]["coding"])), key=cost, default=None)


def expected(c, qual, rate):
    # at the top the last candidate repeats, so a failure there costs the candidate again
    esc = higher(c, qual) or c
    return c["cost_rel"] + rate * esc["cost_rel"], c["time_rel"] + rate * esc["time_rel"]


def choose(qual, needs):
    rate = FAILURE_RATE[max(0, min(2, max(needs[k] for k in NEEDS)))]
    scored = [(expected(c, qual, rate), c) for c in qual]
    fastest = min(t for (_, t), _ in scored)
    (spend, _), pick = min(((e, c) for e, c in scored if e[1] <= TIME_RATIO * fastest), key=lambda x: x[0][0])
    return pick, f"{pick['name']}: lowest expected cost {spend:g} within {TIME_RATIO}x the fastest expected time"


def fallback(pool, needs):
    unmet = [k for k in NEEDS if not any(meets(c, needs, k) for c in pool)]
    keys = unmet or list(NEEDS)
    pick = max(pool, key=lambda c: (tuple(level(c["lv"][k]) for k in keys), -c["cost_rel"]))
    return pick, (f"no candidate meets the needs (unmet: {', '.join(keys)}): {pick['name']} "
                  f"has the highest levels on them")


def thinking_step(pick, offered, needs):
    if needs.get("thinking", 0) < 1 or pick["effort"] == EFFORTS[-1]:
        return pick, []
    effort = EFFORTS[EFFORTS.index(pick["effort"]) + 1]
    same = [c for c in offered if c["model"] == pick["model"] and c["effort"] == effort and qualifies(c, needs)]
    return (same[0], [f"thinking {needs['thinking']}: one level up from {pick['name']}"]) if same else (pick, [])


def premium_step(pick, premium, request):
    if request.get("up", 0) < 2 or request.get("premium_cap_usd", 0) <= 0:
        return None
    return min((c for c in premium if coding_rank(c) < coding_rank(pick)), key=cost, default=None)


def stepped(pick, pools, request):
    qual, premium = pools
    for _ in range(request.get("up", 0)):
        pick = higher(pick, qual) or premium_step(pick, premium, request) or pick
    for _ in range(request.get("down", 0)):
        pick = max((c for c in qual if c["cost_rel"] < pick["cost_rel"]), key=cost, default=pick)
    return pick


def by_needs(offered, needs, request):
    standard = undominated([c for c in offered if not c["premium"]])
    qual = [c for c in standard if qualifies(c, needs)]
    first, why = choose(qual, needs) if qual else fallback(standard or offered, needs)
    stepped_up, thinking_why = thinking_step(first, offered, needs)
    pick = stepped(stepped_up, (qual or standard, [c for c in offered if c["premium"]]), request)
    steps = [f"up {request.get('up', 0)}, down {request.get('down', 0)}: {pick['name']}"] \
        if pick is not stepped_up else []
    return pick, [why] + thinking_why + steps


def by_review(offered):
    standard = [c for c in offered if not c["premium"]]
    best = [c for c in standard if c["levels"]["intelligence"] == 2]
    if best:
        return min(best, key=cost), ["cheapest standard candidate with intelligence level 2"]
    pick = max(standard or offered, key=lambda c: (level(c["levels"]["intelligence"]), -c["cost_rel"]))
    return pick, ["no standard candidate at intelligence level 2: the highest intelligence level"]


def by_top(offered, request):
    premium = request.get("premium_cap_usd", 0) > 0
    pool = [c for c in offered if (premium or not c["premium"]) and c["ranks"]["intelligence"] is not None]
    if not pool:
        raise ValueError("no candidate with an intelligence rank within the premium cap")
    pick = min(pool, key=lambda c: c["ranks"]["intelligence"])
    return pick, [f"best intelligence rank{'' if premium else ' among standard candidates'}"]


def build_cap(request):
    tokens = TOKENS_PER_PROMPT * request.get("prompt_tokens", 0) * (1 + request.get("change_lines", 0) / 50)
    return int(min(BUILD_CAP[1], max(BUILD_CAP[0], tokens)))


def route(candidates, role, needs, request, observed):
    """Pick one of the offered candidates for role and needs (None for none); request holds up, down,
    premium_cap_usd, prompt_tokens and change_lines, each 0 when absent."""
    offered = [dict(c, lv=levels_of(c, observed)) for c in candidates if eligible(c)]
    if not offered:
        raise ValueError("the routing table offers no candidate")
    if all(c["premium"] for c in offered) and request.get("premium_cap_usd", 0) <= 0:
        # a $0 cap would stop the call at once: refuse, and the driver's halt detail carries this advice
        raise ValueError("only premium candidates are offered and the Fable budget has no room: "
                         "rerun with --allow-fable or use a standard session model")
    asked = dict(PASS_NEEDS) if role == "pass" else dict(needs or NO_NEEDS)
    if role == "review":
        pick, why = by_review(offered)
    elif role == "top":
        pick, why = by_top(offered, request)
    else:
        pick, why = by_needs(offered, asked, request)
    cap_tokens = build_cap(request) if role == "build" else CAP_TOKENS[role]
    cap_usd = max(MIN_CAP_USD, round(cap_tokens * pick["price_in"] / 1000000, 2))
    return {"name": pick["name"], "creator": pick["creator"], "model": pick["model"], "effort": pick["effort"],
            "premium": pick["premium"], "role": role, "levels": pick["lv"], "needs": asked,
            "cap_tokens": cap_tokens,
            "cap_usd": min(cap_usd, request.get("premium_cap_usd", 0)) if pick["premium"] else cap_usd,
            "why": "; ".join([f"role {role}"] + why)}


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


def room(record, plan, plan_phases, phase):
    """The weekly percent a Fable call of the plan's phase may still take."""
    phase_used = sum(c["percent"] for c in record["calls"] if c["plan"] == plan and c["phase"] == phase)
    left = min(WEEK_PERCENT - record["used"], PLAN_PERCENT / plan_phases - phase_used)
    return max(0.0, left)


def percent_per_usd(record):
    return record["rates"]["percent_per_usd"] * record["rates"]["fable_weight"]


def cap_usd(record, room):
    dollars = room / percent_per_usd(record)
    return dollars if dollars >= MIN_CALL_USD else 0.0


def charged(record, call):
    """The record with call (its cost in dollars) charged in weekly percent."""
    percent = call["cost"] * percent_per_usd(record)
    return {**record, "used": record["used"] + percent, "calls": [*record["calls"], {**call, "percent": percent}]}


def off_reason(record, room):
    if record["used"] >= WEEK_PERCENT:
        return "week share spent"
    return "phase share spent" if room <= 0 else "room under one useful call"


def premium_cap(record, room, allow):
    """(the premium dollar cap, the feed's line saying why Fable is off or ''): Fable only with room or allow."""
    if allow:
        return math.inf, ""
    cap = cap_usd(record, room)
    return cap, "" if cap else f"Fable off: {off_reason(record, room)}"
