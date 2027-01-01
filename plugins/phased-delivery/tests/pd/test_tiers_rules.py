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
