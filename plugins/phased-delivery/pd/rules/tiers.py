"""Two-pick routing over models.json's rows: a model step from the concept needs and an effort from the thinking need,
the row each call takes, whether a haiku-high pick takes the fast row, and the highest needs of a phase's stages.

Pure: no file, process or clock access. A row's ratings meet a need at or below them.
"""

from pd.rules.load import NEEDS, needs
from pd.rules.pushback import pick_name, routed

WEEK = 7 * 86400
FAST_ROOM = 40  # the weekly percent left that the fast row needs at the week's start, falling to 0 at its end
REVISE_NEEDS = {"comprehension": 2, "context": 2, "thinking": 0}
PASS_NEEDS = {"comprehension": 1, "context": 1, "thinking": 3}
PLAN_NEEDS = {"comprehension": 2, "context": 2, "thinking": 3}
CURATOR_NEEDS = {"comprehension": 2, "context": 2, "thinking": 2}
STILL = {"up": 0, "down": 0, "premium_cap_usd": 0}


def meets(row: dict, needs: dict) -> bool:
    return all(row["ratings"][k] >= needs[k] for k in NEEDS)


def ladder(rows: list[dict]) -> list[int]:
    """The standard model steps offered, lowest first."""
    return sorted({r["step"] for r in rows if not r["premium"]})


def _standard(rows):
    return [r for r in rows if not r["premium"]]


def _rank(row):
    """A standard row's place on the ladder: its model step, then its effort, read from its thinking rating."""
    return row["step"], row["ratings"]["thinking"]


def _high_row(rows, step):
    """The step's high row: its row rated highest in thinking."""
    return max((r for r in _standard(rows) if r["step"] == step), key=_rank)


def _top_row(rows):
    """The top standard row: the high row of the top model step."""
    return _high_row(rows, ladder(rows)[-1])


def _cheapest(rows, needs):
    """The cheapest standard row meeting every need, else the top standard row."""
    met = [r for r in _standard(rows) if meets(r, needs)]
    return min(met, key=lambda r: r["cost"]) if met else _top_row(rows)


def _paced(rows, pick, fast):
    """The cheapest fast row in place of a step-0 pick while the week has room."""
    quick = [r for r in _standard(rows) if r["fast"]] if fast and pick["step"] == 0 else []
    return min(quick, key=lambda r: r["cost"], default=pick)


def _up(rows, row):
    """One step up: effort first, to the step's high row, then the next model step's high row; None past the top."""
    high = _high_row(rows, row["step"])
    if _rank(row) < _rank(high):
        return high
    above = [s for s in ladder(rows) if s > row["step"]]
    return _high_row(rows, above[0]) if above else None


def _down(rows, row):
    """One step down: a high row takes its step's next row below it, else the previous step's high row; the lowest
    row stays."""
    same = [r for r in _standard(rows) if r["step"] == row["step"] and _rank(r) < _rank(row)]
    below = [s for s in ladder(rows) if s < row["step"]]
    if same and row == _high_row(rows, row["step"]):
        return max(same, key=_rank)
    return _high_row(rows, below[-1]) if below else row


def _walk(rows, row, net):
    """The row net steps up from row, down when net is negative; None when a step up passes the top standard row."""
    if row is None or net == 0:
        return row
    if net > 0:
        return _walk(rows, _up(rows, row), net - 1)
    return _walk(rows, _down(rows, row), net + 1)


def rated(row: dict) -> int:
    return sum(row["ratings"].values())


def premium_pick(rows: list[dict], needs: dict) -> dict | None:
    """The cheapest premium row meeting needs, else the highest-rated premium row; None when none is offered."""
    premium = [r for r in rows if r["premium"]]
    met = [r for r in premium if meets(r, needs)]
    return min(met, key=lambda r: r["cost"]) if met else max(premium, key=rated, default=None)


def build_step(rows: list[dict], needs: dict) -> int:
    """The standard model step of the build pick for needs."""
    return _cheapest(rows, needs)["step"]


def pinned_row(rows: list[dict], pinned: str, key: str) -> dict:
    """The offered row named pinned ("model effort"); ValueError naming build.json's key for a name no row has."""
    pick = next((r for r in rows if pick_name(r) == pinned), None)
    if pick is None:
        raise ValueError(f"{key} {pinned!r} is not an offered row")
    return pick


def _start(rows: list[dict], needs: dict, pin: dict | None) -> dict:
    """The row a build's ladder starts at: the pinned row, the top standard row for a pinned premium row, else the
    cheapest row meeting the needs."""
    if pin is None:
        return _cheapest(rows, needs)
    return _top_row(rows) if pin["premium"] else pin


def _pin_why(request, key):
    return {"session": "pinned at the held session's pick",
            "step-up": "pinned at the pick the step-up try leaves",
            "build.json": f"pinned by build.json's {key}"}[request.get("pin_from", "build.json")]


def build(rows: list[dict], needs: dict, request: dict, fast: bool, key: str = "stage_pairs") -> tuple[dict, str]:
    """The build pick; key is the build.json setting a pin in request comes from, named when it fails. A pinned
    premium row is kept only while the premium cap has room."""
    named = pinned_row(rows, request["pinned"], key) if "pinned" in request else None
    base = _start(rows, needs, named)
    pin = None if named and named["premium"] and request["premium_cap_usd"] <= 0 else named
    net = request["up"] - request["down"]
    steps = f"up {request['up']}, down {request['down']}"
    if pin is not None and net == 0:
        return pin, f"{_pin_why(request, key)}, {steps}"
    stepped = _walk(rows, base, net)
    premium = premium_pick(rows, needs) if request["up"] >= 2 and request["premium_cap_usd"] > 0 else None
    if stepped is None and premium is not None:
        return premium, f"up {request['up']} past the top standard row: the premium step"
    pick = _paced(rows, stepped or _top_row(rows), fast and net >= 0)  # a pick stepped down is not moved back
    return pick, f"{'pinned' if pin else 'needs met'} at {pick_name(base)}, {steps}"


def passed(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    del needs  # a pass has fixed needs
    pick, why = build(rows, PASS_NEEDS, request, fast)
    return pick, f"pass, routed as a build: {why}"


def review(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    """The cheapest row meeting review needs, or the offered row the request pins."""
    del needs, fast
    if "pinned" not in request:
        return _cheapest(rows, {"comprehension": 2, "context": 2, "thinking": 5}), "review: standard row for review needs"
    return pinned_row(rows, request["pinned"], "review_pair"), f"review: {_pin_why(request, 'review_pair')}"


def top(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    del needs, fast
    premium = max((r for r in rows if r["premium"]), key=rated, default=None)
    if request["premium_cap_usd"] > 0 and premium is not None:
        return premium, "top: the highest-rated premium row"
    return _top_row(rows), "top: no premium room or row, the top standard row"


def prepare(rows: list[dict], needs: dict, request: dict, fast: bool) -> tuple[dict, str]:
    """The build pick for needs one step down, never below the high row of the lowest model step from 1 up, then
    request's `up` steps up to the top standard row."""
    del fast
    base = _cheapest(rows, needs)
    floor = _high_row(rows, ([s for s in ladder(rows) if s >= 1] or ladder(rows)[-1:])[0])
    start = max(_down(rows, base), floor, key=_rank)
    pick = _walk(rows, start, request["up"]) or _top_row(rows)
    return pick, (f"prepare: one step down from the build pick {pick_name(base)}, at least {pick_name(floor)}, "
                  f"up {request['up']}")


def brief(rows: list[dict], needs: dict, request: dict, fast: bool) -> tuple[dict, str]:
    """The build pick when it is at model step 0, else the highest row at step 1 or below, else the lowest row."""
    del request  # a brief call takes no retry step: its stage is work a step-1 model can build
    base = _cheapest(rows, needs)
    if base["step"] == 0:
        return _paced(rows, base, fast), f"brief: the build pick at step 0, {pick_name(base)}"
    low = [r for r in _standard(rows) if r["step"] <= 1]
    pick = max(low, key=_rank) if low else min(_standard(rows), key=_rank)
    return pick, f"brief: the build pick {pick_name(base)} is above step 0, so {pick_name(pick)}"


def plan(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    del needs  # level 1 has fixed needs: opus high, the premium step only at up 2
    pick, why = build(rows, PLAN_NEEDS, request, fast, "plan_pair")
    return pick, f"plan, routed as a build: {why}"


def outline(rows: list[dict], needs: dict, request: dict, fast: bool) -> tuple[dict, str]:
    pick, why = build(rows, needs, request, fast, "outline_pair")
    return pick, f"outline, routed as a build: {why}"


def revise(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    del needs, request, fast  # a revise takes the cheapest row rated comprehension 2 and context 2, whatever built it
    pick = _cheapest(rows, REVISE_NEEDS)
    return pick, f"revise: the cheapest standard row rated comprehension 2 and context 2, {pick_name(pick)}"


def test_writer(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    del needs, request, fast
    return _cheapest(rows, {"comprehension": 1, "context": 1, "thinking": 2}), "test-writer: standard row for test writing needs"


def test_reviewer(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    del needs, request, fast
    return _cheapest(rows, {"comprehension": 2, "context": 2, "thinking": 2}), "test-reviewer: standard row for test review needs"


def curator(rows: list[dict], needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    del needs, request, fast
    return _cheapest(rows, CURATOR_NEEDS), "curator: standard row for judging text and its diff"


ROLE_RULES = {"build": build, "pass": passed, "review": review, "top": top, "prepare": prepare, "brief": brief,
              "revise": revise, "plan": plan, "outline": outline, "test-writer": test_writer,
              "test-reviewer": test_reviewer, "curator": curator, "curator-check": curator}


def choose(rows: list[dict], role: str, needs: dict | None, request: dict, fast: bool) -> tuple[dict, str]:
    """The row role takes for needs and request among the offered rows, the fast row for a step-0 pick when fast,
    and why."""
    return ROLE_RULES[role](rows, needs, request, fast)


def stage_tiers(rows: dict, found: dict) -> dict:
    """Route stages with dimensions on every offered tool."""
    return {sid: _tiered(rows, s) if "dims" in s else s for sid, s in found.items()}


def _tiered(rows, s):
    level = needs(s["dims"])
    picks = {tool: choose(offers, "build", level, STILL, False)[0] for tool, offers in rows.items()}
    brief_picks = {tool: choose(offers, "brief", level, STILL, False)[0] for tool, offers in rows.items()}
    # Equal needs route to step 0 on both tools or on neither, and only that decides the facts and candidates.
    step = next(iter(picks.values()))["step"]
    return {**s, "picks": picks, "brief_picks": brief_picks, "step": step, **routed(s["brief"], s["dims"], step)}


def week_left(resets_at: float, now: float) -> float:
    """The share of the week still to run at now, 0 to 1, for a week that resets at resets_at; every pace rule (the
    fast row, the Fable gate, claude_usage's verdict) measures from it."""
    return min(max((resets_at - now) / WEEK, 0.0), 1.0)


def tier0_fast(used: float | None, resets_at: float | None, now: float) -> bool:
    """Whether a step-0 pick may take the fast row: the week's weekly used percent and reset time at now."""
    if used is None or resets_at is None:
        return False
    return 100 - used >= FAST_ROOM * week_left(resets_at, now)


def highest(needs: list[dict]) -> dict:
    """The highest of each need across needs."""
    top = dict.fromkeys(NEEDS, 0)
    for n in needs:
        top = {k: max(top[k], n[k]) for k in NEEDS}
    return top
