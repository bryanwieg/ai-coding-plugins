"""Tier routing over models.json's rows: the row each call takes, whether tier 0 takes its fast row, and the
highest needs of a phase's stages.

Pure: no file, process or clock access. A row's ratings meet a need at or below them.
"""

from pd.rules.load import NEEDS

WEEK = 7 * 86400
FAST_ROOM = 40  # the weekly percent left that tier 0's fast row needs at the week's start, falling to 0 at its end
TOP_THINKING = 3  # the highest thinking rating; the thinking need sums five flags, so it runs to 5
REVISE_NEEDS = {"coding": 0, "comprehension": 2, "context": 2, "thinking": 0}
PASS_NEEDS = {"coding": 1, "comprehension": 1, "context": 1, "thinking": 0}
PLAN_NEEDS = {"coding": 2, "comprehension": 2, "context": 2, "thinking": 0}


def meets(row: dict, needs: dict) -> bool:
    capped = {**needs, "thinking": min(needs["thinking"], TOP_THINKING)}
    return all(row["ratings"][k] >= capped[k] for k in NEEDS)


def ladder(rows: list[dict]) -> list[int]:
    """The standard tiers offered, lowest first."""
    return sorted({r["tier"] for r in rows if not r["premium"]})


def row_at(rows: list[dict], tier: int, fast: bool) -> dict:
    """The tier's fast row when fast and it has one, else its cheapest row."""
    at = [r for r in rows if r["tier"] == tier and not r["premium"]]
    quick = [r for r in at if r["fast"]] if fast else []
    return min(quick or at, key=lambda r: r["cost"])


def rated(row: dict) -> int:
    return sum(row["ratings"].values())


def premium_pick(rows: list[dict], needs: dict) -> dict | None:
    """The cheapest premium row meeting needs, else the highest-rated premium row; None when none is offered."""
    premium = [r for r in rows if r["premium"]]
    met = [r for r in premium if meets(r, needs)]
    return min(met, key=lambda r: r["cost"]) if met else max(premium, key=rated, default=None)


def build_tier(rows: list[dict], needs: dict) -> int:
    """The lowest standard tier with a row meeting needs, else the top standard tier."""
    met = [r["tier"] for r in rows if not r["premium"] and meets(r, needs)]
    return min(met) if met else ladder(rows)[-1]


def pinned_row(rows: list[dict], pinned: str, key: str) -> dict:
    """The offered row named pinned ("model effort"); ValueError naming build.json's key for a name no row has."""
    pick = next((r for r in rows if f"{r['model']} {r['effort']}" == pinned), None)
    if pick is None:
        raise ValueError(f"{key} {pinned!r} is not an offered row")
    return pick


def _start(rows: list[dict], needs: dict, pin: dict | None) -> int:
    """The tier a build's ladder starts at: the pinned row's, the top standard tier for a pinned premium row, else
    the needs'."""
    if pin is None:
        return build_tier(rows, needs)
    return ladder(rows)[-1] if pin["premium"] else pin["tier"]


def build(rows: list[dict], needs: dict, request: dict, fast: bool, key: str = "stage_pairs") -> tuple[dict, str]:
    """The build pick; key is the build.json setting a pin in request comes from, named when it fails. A pinned
    premium row is kept only while the premium cap has room."""
    tiers = ladder(rows)
    named = pinned_row(rows, request["pinned"], key) if "pinned" in request else None
    base = _start(rows, needs, named)
    pin = None if named and named["premium"] and request["premium_cap_usd"] <= 0 else named
    index = tiers.index(base) + request["up"] - request["down"]
    premium = premium_pick(rows, needs) if request["up"] >= 2 and request["premium_cap_usd"] > 0 else None
    if index >= len(tiers) and premium is not None:
        return premium, f"up {request['up']} past the top standard tier: the premium step"
    steps = f"up {request['up']}, down {request['down']}"
    if pin is not None and index == tiers.index(base):
        return pin, f"pinned by build.json's {key}, {steps}"
    tier = tiers[min(max(index, 0), len(tiers) - 1)]
    return row_at(rows, tier, fast), f"{'pinned' if pin else 'needs met'} at tier {base}, {steps}"


def passed(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    del needs  # a pass has fixed needs
    pick, why = build(rows, PASS_NEEDS, request, fast)
    return pick, f"pass, routed as a build: {why}"


def review(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    """The top standard tier whatever the stage, or the offered row the request pins; ValueError for a pinned name
    no row has."""
    del needs
    if "pinned" not in request:
        return row_at(rows, ladder(rows)[-1], fast), "review: the top standard tier"
    return pinned_row(rows, request["pinned"], "review_pair"), "review: pinned by build.json's review_pair"


def top(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    premium = max((r for r in rows if r["premium"]), key=rated, default=None)
    if request["premium_cap_usd"] > 0 and premium is not None:
        return premium, "top: the highest-rated premium row"
    pick, _ = review(rows, needs, request, fast)
    return pick, "top: no premium room, the review pick"


def prepare(rows: list[dict], needs: dict, request: dict, fast: bool) -> tuple[dict, str]:
    tiers = ladder(rows)
    base = build_tier(rows, needs)
    upper = [t for t in tiers if t >= 1] or tiers[-1:]
    below = [t for t in upper if t < base]
    start = below[-1] if below else upper[0]
    tier = tiers[min(tiers.index(start) + request["up"], len(tiers) - 1)]
    return row_at(rows, tier, fast), (f"prepare: one tier below the build pick's tier {base}, at least tier 1, "
                                      f"up {request['up']}")


def brief(rows: list[dict], needs: dict, request: dict, fast: bool) -> tuple[dict, str]:
    del request  # a brief call takes no retry step: its stage is work a tier-1 model can build
    tiers = ladder(rows)
    base = build_tier(rows, needs)
    fit = [t for t in tiers if t <= min(base, 1)] or tiers[:1]
    return row_at(rows, fit[-1], fast), f"brief: the lower of the build pick's tier {base} and tier 1, tier {fit[-1]}"


def plan(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    del needs  # level 1 has fixed needs: the top standard tier, the premium step only at up 2
    pick, why = build(rows, PLAN_NEEDS, request, fast, "plan_pair")
    return pick, f"plan, routed as a build: {why}"


def outline(rows: list[dict], needs: dict, request: dict, fast: bool) -> tuple[dict, str]:
    pick, why = build(rows, needs, request, fast, "outline_pair")
    return pick, f"outline, routed as a build: {why}"


def revise(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    del needs, request  # a revise takes the lowest tier rated comprehension 2 and context 2, whatever built the stage
    tier = build_tier(rows, REVISE_NEEDS)
    return row_at(rows, tier, fast), f"revise: the lowest standard tier rated comprehension 2 and context 2, tier {tier}"


def test_writer(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    """The offered row sonnet medium, else the pass pick."""
    try:
        return pinned_row(rows, "sonnet medium", "test-writer"), "test-writer: the offered row sonnet medium"
    except ValueError:
        pick, _ = passed(rows, needs, request, fast)
        return pick, "test-writer: sonnet medium not offered, the pass pick"


def test_reviewer(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    """The offered row opus medium, else the review pick."""
    try:
        return pinned_row(rows, "opus medium", "test-reviewer"), "test-reviewer: the offered row opus medium"
    except ValueError:
        pick, _ = review(rows, needs, request, fast)
        return pick, "test-reviewer: opus medium not offered, the review pick"


ROLE_RULES = {"build": build, "pass": passed, "review": review, "top": top, "prepare": prepare, "brief": brief,
              "revise": revise, "plan": plan, "outline": outline, "test-writer": test_writer,
              "test-reviewer": test_reviewer}


def choose(rows: list[dict], role: str, needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    """The row role takes for needs and request among the offered rows, tier 0's fast row when fast, and why."""
    return ROLE_RULES[role](rows, needs, request, fast)


def week_left(resets_at: float, now: float) -> float:
    """The share of the week still to run at now, 0 to 1, for a week that resets at resets_at; every pace rule (the
    fast row, the Fable gate, claude_usage's verdict) measures from it."""
    return min(max((resets_at - now) / WEEK, 0.0), 1.0)


def tier0_fast(used: float | None, resets_at: float | None, now: float) -> bool:
    """Whether tier 0 may take its fast row: the week's weekly used percent and reset time at now."""
    if used is None or resets_at is None:
        return False
    return 100 - used >= FAST_ROOM * week_left(resets_at, now)


def highest(needs: list[dict]) -> dict:
    """The highest of each need across needs."""
    top = dict.fromkeys(NEEDS, 0)
    for n in needs:
        top = {k: max(top[k], n[k]) for k in NEEDS}
    return top
