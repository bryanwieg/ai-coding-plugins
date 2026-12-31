import json
from pathlib import Path

import pytest

from pd.rules import tiers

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
