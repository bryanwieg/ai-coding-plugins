"""The tier rules of pd.rules.tiers over the plugin's models.json rows."""
import json
from pathlib import Path

import pytest

from pd.rules import tiers

ROWS = json.loads((Path(__file__).resolve().parents[2] / "models.json").read_text())["candidates"]


def needs(coding, comprehension, context, thinking):
    return {"coding": coding, "comprehension": comprehension, "context": context, "thinking": thinking}


def asked(up=0, down=0):
    return {"up": up, "down": down, "premium_cap_usd": 0.0}


LOW = needs(1, 1, 0, 1)
CASES = [  # rows, role, needs, request, fast, the (model, effort) picked
    (ROWS, "build", LOW, asked(up=1), False, ("opus", "medium")),
    (ROWS, "build", LOW, asked(down=1), False, ("haiku", "high")),
    (ROWS, "build", needs(0, 0, 0, 0), asked(), False, ("haiku", "high")),
    (ROWS, "top", None, asked(), False, ("opus", "high")),
    (ROWS, "prepare", LOW, asked(), True, ("sonnet", "high")),
]


@pytest.mark.parametrize("rows, role, given, asking, fast, want", CASES)
def test_choose_table(rows, role, given, asking, fast, want):
    pick, why = tiers.choose(rows, role, given, asking, fast)
    assert (pick["model"], pick["effort"]) == want and why
