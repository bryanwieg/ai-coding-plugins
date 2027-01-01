import json
from pathlib import Path

import pytest

from pd.rules import tiers
from pd.rules.items import stage_items

ROWS = [r for r in json.loads((Path(__file__).resolve().parents[2] / "models.json").read_text())["candidates"]
        if r["tool"] == "claude-code"]


def needs(comprehension, context, thinking):
    return {"comprehension": comprehension, "context": context, "thinking": thinking}


def asked(up=0, down=0):
    return {"up": up, "down": down, "premium_cap_usd": 0.0}


LOW = needs(1, 0, 1)
CASES = [
    (ROWS, "build", LOW, asked(up=1), False, ("sonnet", "high")),
    (ROWS, "build", LOW, asked(down=1), False, ("haiku", "high")),
    (ROWS, "build", needs(0, 0, 0), asked(), False, ("haiku", "high")),
    (ROWS, "top", None, asked(), False, ("opus", "high")),
    (ROWS, "prepare", LOW, asked(), True, ("sonnet", "high")),
]


@pytest.mark.parametrize("rows, role, given, asking, fast, want", CASES)
def test_choose_table(rows, role, given, asking, fast, want):
    pick, why = tiers.choose(rows, role, given, asking, fast)
    assert (pick["model"], pick["effort"]) == want and why


def test_step_down_to_step_0_is_not_paced():
    """With room in the week (fast), a build stepped down to step 0 is not swapped back to the fast row."""
    picks = [tiers.choose(ROWS, "build", given, asking, True)[0] for given, asking in (
        (needs(1, 0, 1), asked(down=1)), (needs(0, 0, 1), asked(down=1)), (needs(0, 0, 1), asked()))]
    assert [(p["model"], p["effort"]) for p in picks] == [("haiku", "high"), ("haiku", "high"), ("sonnet", "medium")]
    for role in ("build", "brief"):
        pick, why = tiers.choose(ROWS, role, needs(0, 0, 1), asked(), True)
        assert "haiku high" in why and f"fast pick {tiers.pick_name(pick)}" in why


def test_outline_holds_the_candidates_its_brief_call_will_list():
    """No check covers a relied-on module yet, so each counts toward the span of 10 that holds top-step."""
    dims = {"reasoning": 0, "span": 8, "modules": 2, "context_lines": 0, "thinking": 0, "change_lines": 90}
    for relied, held in ((1, []), (2, ["top-step"])):
        cites = [{"where": f"app/m{n}.py:1-2", "shows": "x", "fact": "y"} for n in range(relied)]
        brief = {"provides": [{"name": "f"}], "uses": [], "files": [],
                 "load": {"pattern": None, "choices": [], "semantics": [], "after_run": False, "retires": [],
                          "relies_on": cites}}
        stage = tiers.stage_tiers({"claude-code": ROWS}, {"01.1": {"brief": brief, "dims": dims}})["01.1"]
        assert stage["held"] == held
        assert [i["rule"] for i in stage_items(ROWS, brief, dims, []) if i["kind"] == "candidate"] == held
