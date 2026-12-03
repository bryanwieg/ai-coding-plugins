"""Route one call: match a role's needs to the levels of the candidates the tool offers.

A candidate's coding level comes from the routing table; its comprehension and context levels are
its intelligence level until observed levels replace them. Levels run -1 to 2, null meets no need.
"""

import json
import math
from pathlib import Path

EFFORTS = ("low", "medium", "high")  # thinking is capped at high: levels above it never qualify
PICK_CEILING = {"Fable": "medium"}  # premium models are picked at this thinking level at most
NEEDS = ("coding", "comprehension", "context")
PROPERTIES = ("coding", "intelligence", "comprehension", "context")
FAILURE_RATE = (0.25, 0.4, 0.6)  # by the highest need
TIME_RATIO = 1.5
PASS_NEEDS = {"coding": 1, "comprehension": 1, "context": 1, "thinking": 0}
CAP_TOKENS = {"pass": 400000, "review": 1000000, "top": 1000000}
BUILD_CAP = (150000, 1500000)
TOKENS_PER_PROMPT = 15  # 95th percentile of build tokens per prompt token and change size was 12.9
MIN_CAP_USD = 0.25
TABLE_KEYS = ("format", "fingerprint", "checked", "floors", "candidates")
CANDIDATE_KEYS = ("creator", "model", "effort", "name", "premium", "price_in", "levels", "ranks",
                  "cost_rel", "time_rel")


def load_table(path):
    table = json.loads(Path(path).read_text())
    missing = [k for k in TABLE_KEYS if k not in table]
    for i, c in enumerate(table.get("candidates", [])):
        missing += [f"candidates[{i}].{k}" for k in CANDIDATE_KEYS if k not in c]
    if missing:
        raise ValueError(f"{path}: the routing table has no key {missing[0]}")
    return table


def load_observed(path):
    file = Path(path)
    return json.loads(file.read_text()) if file.exists() else {}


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


def met_in(pool, needs, k):
    return any(meets(c, needs, k) for c in pool)


def qualifies(c, needs):
    met = all(meets(c, needs, k) for k in NEEDS)
    # below coding level 1 only the lightest stages may try it
    return met and (c["lv"]["coding"] >= 1 or not any(needs.values()))


def dominates(d, c):
    at_least = all(level(d["lv"][k]) >= level(c["lv"][k]) for k in PROPERTIES)
    better = d["cost_rel"] < c["cost_rel"] or any(level(d["lv"][k]) > level(c["lv"][k]) for k in PROPERTIES)
    return at_least and d["cost_rel"] <= c["cost_rel"] and better


def dominated(c, pool):
    return any(dominates(d, c) for d in pool)


def undominated(pool):
    return [c for c in pool if not dominated(c, pool)]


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
    unmet = [k for k in NEEDS if not met_in(pool, needs, k)]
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
    """Pick one of the offered candidates for role and needs; request holds up, down, premium_cap_usd,
    prompt_tokens and change_lines, each 0 when absent."""
    offered = [dict(c, lv=levels_of(c, observed)) for c in candidates if eligible(c)]
    if not offered:
        raise ValueError("the routing table offers no candidate")
    if all(c["premium"] for c in offered) and request.get("premium_cap_usd", 0) <= 0:
        # a $0 cap would stop the call at once: refuse, and the driver's halt detail carries this advice
        raise ValueError("only premium candidates are offered and the Fable budget has no room: "
                         "rerun with --allow-fable or use a standard session model")
    asked = dict(PASS_NEEDS) if role == "pass" else dict(needs)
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
