"""The tier rules of pd.rules.tiers over the plugin's models.json rows."""
import json
from pathlib import Path

import pytest

from pd.rules import tiers

ROWS = json.loads((Path(__file__).resolve().parents[2] / "models.json").read_text())["candidates"]
STANDARD = [r for r in ROWS if not r["premium"]]
DAY = 86400
NOW = 1_000_000.0


def needs(coding, comprehension, context, thinking):
    return {"coding": coding, "comprehension": comprehension, "context": context, "thinking": thinking}


def asked(up=0, down=0, cap=0.0):
    return {"up": up, "down": down, "premium_cap_usd": cap}


LOW, MID, HIGH, TOP = needs(1, 1, 0, 1), needs(2, 1, 0, 1), needs(2, 2, 0, 1), needs(2, 2, 2, 3)
CASES = [  # rows, role, needs, request, fast, the (model, effort) picked
    (ROWS, "build", LOW, asked(), False, ("sonnet", "high")),
    (ROWS, "build", MID, asked(), False, ("sonnet", "high")),  # sonnet high is rated coding 2
    (ROWS, "build", HIGH, asked(), False, ("opus", "high")),
    (ROWS, "build", needs(2, 2, 2, 4), asked(), False, ("opus", "high")),
    (ROWS, "build", needs(2, 2, 2, 5), asked(), False, ("opus", "high")),
    (ROWS, "build", needs(1, 1, 1, 4), asked(), False, ("opus", "high")),
    (ROWS, "build", needs(3, 0, 0, 0), asked(), False, ("opus", "high")),
    (ROWS, "build", LOW, asked(up=1), False, ("opus", "medium")),
    (ROWS, "build", LOW, asked(up=2, cap=20.0), False, ("opus", "high")),
    (ROWS, "build", LOW, asked(up=3, cap=20.0), False, ("fable", "low")),
    (ROWS, "build", TOP, asked(up=2, cap=20.0), False, ("fable", "medium")),
    (ROWS, "build", HIGH, asked(up=1, cap=20.0), False, ("opus", "high")),
    (ROWS, "build", MID, asked(up=2), False, ("opus", "high")),
    (STANDARD, "build", MID, asked(up=2, cap=20.0), False, ("opus", "high")),
    (ROWS, "build", HIGH, asked(up=2, cap=20.0), False, ("fable", "medium")),
    (ROWS, "build", HIGH, asked(down=1), False, ("opus", "medium")),
    (ROWS, "build", LOW, asked(down=1), False, ("haiku", "high")),
    (ROWS, "build", LOW, asked(down=1), True, ("sonnet", "medium")),
    (ROWS, "build", LOW, asked(down=3), False, ("haiku", "high")),
    (ROWS, "build", needs(0, 0, 0, 0), asked(), True, ("sonnet", "medium")),
    (ROWS, "build", needs(0, 0, 0, 0), asked(), False, ("haiku", "high")),
    (ROWS, "build", MID, {**asked(), "pinned": "sonnet high"}, False, ("sonnet", "high")),
    (ROWS, "build", MID, {**asked(up=1), "pinned": "sonnet high"}, False, ("opus", "medium")),
    (ROWS, "build", LOW, {**asked(up=2), "pinned": "sonnet high"}, False, ("opus", "high")),
    (ROWS, "build", LOW, {**asked(down=1), "pinned": "sonnet high"}, False, ("haiku", "high")),
    (ROWS, "build", LOW, {**asked(cap=20.0), "pinned": "fable medium"}, False, ("fable", "medium")),
    (ROWS, "build", LOW, {**asked(), "pinned": "fable medium"}, False, ("opus", "high")),
    (ROWS, "pass", None, asked(), True, ("sonnet", "high")),
    (ROWS, "review", None, asked(cap=20.0), True, ("opus", "high")),
    (ROWS, "review", None, {**asked(cap=20.0), "pinned": "opus medium"}, True, ("opus", "medium")),
    (ROWS, "top", None, asked(cap=20.0), False, ("fable", "medium")),
    (ROWS, "top", None, asked(), False, ("opus", "high")),
    (STANDARD, "top", None, asked(cap=20.0), False, ("opus", "high")),
    (ROWS, "prepare", HIGH, asked(), False, ("opus", "medium")),
    (ROWS, "prepare", needs(1, 2, 0, 0), asked(), False, ("sonnet", "high")),
    (ROWS, "prepare", LOW, asked(), True, ("sonnet", "high")),
    (ROWS, "prepare", needs(0, 0, 0, 0), asked(), True, ("sonnet", "high")),
    (ROWS, "prepare", HIGH, asked(up=1), False, ("opus", "high")),
    (ROWS, "prepare", LOW, asked(up=1), False, ("opus", "medium")),
    (ROWS, "prepare", HIGH, asked(up=3), False, ("opus", "high")),  # never past the top standard tier
    (ROWS, "plan", None, asked(), False, ("opus", "high")),
    (ROWS, "plan", None, asked(up=1, cap=20.0), False, ("opus", "high")),
    (ROWS, "plan", None, asked(up=2), False, ("opus", "high")),
    (ROWS, "plan", None, asked(up=2, cap=20.0), False, ("fable", "medium")),
    (ROWS, "outline", LOW, asked(), False, ("sonnet", "high")),
    (ROWS, "outline", LOW, asked(up=1), False, ("opus", "medium")),
    (ROWS, "outline", HIGH, asked(), False, ("opus", "high")),
    (ROWS, "revise", LOW, asked(), False, ("opus", "medium")),
    (ROWS, "revise", TOP, asked(up=2), False, ("opus", "medium")),
    (ROWS, "revise", LOW, asked(), True, ("opus", "medium")),
]


@pytest.mark.parametrize("rows, role, given, asking, fast, want", CASES)
def test_choose_table(rows, role, given, asking, fast, want):
    pick, why = tiers.choose(rows, role, given, asking, fast)
    assert (pick["model"], pick["effort"]) == want and why


def test_review_pair_not_offered():
    with pytest.raises(ValueError, match="review_pair 'opus low' is not an offered row"):
        tiers.choose(ROWS, "review", None, {**asked(), "pinned": "opus low"}, False)


@pytest.mark.parametrize("role,key", [("plan", "plan_pair"), ("outline", "outline_pair"), ("build", "stage_pairs")])
def test_pin_names_its_key(role, key):
    assert key in tiers.choose(ROWS, role, MID, {**asked(), "pinned": "sonnet high"}, False)[1]
    with pytest.raises(ValueError, match=f"^{key} 'opus low' is not an offered row"):
        tiers.choose(ROWS, role, MID, {**asked(), "pinned": "opus low"}, False)


@pytest.mark.parametrize("used, resets_at, want", [
    (59.0, NOW + 7 * DAY, True), (60.0, NOW + 7 * DAY, True), (60.1, NOW + 7 * DAY, False),
    (80.0, NOW + 3.5 * DAY, True), (80.1, NOW + 3.5 * DAY, False),
    (99.9, NOW + 60, True), (100.0, NOW, True), (100.0, NOW - DAY, True), (95.0, NOW + 9 * DAY, False),
    (None, NOW + DAY, False), (10.0, None, False), (None, None, False),
])
def test_tier0_pace(used, resets_at, want):
    assert tiers.tier0_fast(used, resets_at, NOW) is want
