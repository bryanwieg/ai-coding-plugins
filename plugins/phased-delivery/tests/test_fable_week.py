import json
from pathlib import Path
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fable_week  # noqa: E402


def call(plan, cost, stage="04.1"):
    return {"plan": plan, "phase": "04", "stage": stage, "model": "fable", "effort": "medium", "cost": cost}


def test_charge_room_and_cap(tmp_path):
    path = tmp_path / "fable-week.json"
    future = time.time() + 86400
    assert fable_week.load(path, future) == {"resets_at": future, "used": 0.0, "rates": fable_week.START_RATES,
                                             "calls": []}
    path.unlink()

    # a charge into no file leaves the reset time unknown; the next load with one keeps it, so the week can end
    first = fable_week.charge(path, call("/plans/a", 3.60))
    assert json.loads(path.read_text())["resets_at"] is None
    assert fable_week.load(path, future)["calls"] == first["calls"]
    assert json.loads(path.read_text())["resets_at"] == future
    assert first["calls"][0]["percent"] == pytest.approx(0.504)
    assert first["used"] == pytest.approx(0.504)

    # new rates apply to later charges only: 6 dollars at 0.25 x 2.0 is 3.0
    fable_week.set_rates(path, 0.25, 2.0)
    second = fable_week.charge(path, call("/plans/b", 6.0, "04.2"))
    assert [c["percent"] for c in second["calls"]] == pytest.approx([0.504, 3.0])
    assert second["used"] == pytest.approx(3.504)

    # plans apart: the other plan's phase 04 does not use this plan's share
    room = fable_week.room(second, "/plans/a", 4, "04")
    assert room == pytest.approx(50 / 12.25 / 4 - 0.504)
    assert round(room, 2) == 0.52
    assert fable_week.room(second, "/plans/b", 4, "04") == 0.0
    assert fable_week.room({**second, "used": 50.0}, "/plans/c", 4, "01") == 0.0

    fable_week.set_rates(path, 0.10, 1.4)
    start = fable_week.load(path)
    assert fable_week.cap_usd(start, 0.52) == pytest.approx(3.714, abs=0.001)
    assert fable_week.cap_usd(start, 0.4) == 0.0

    # a passed reset starts an empty week and keeps the learned rates
    fable_week.set_rates(path, 0.12, 1.5)
    path.write_text(json.dumps({**json.loads(path.read_text()), "resets_at": time.time() - 1}))
    reset = fable_week.load(path, future)
    assert reset == {"resets_at": future, "used": 0.0,
                     "rates": {"percent_per_usd": 0.12, "fable_weight": 1.5}, "calls": []}

    path.write_text("{not json")
    with pytest.raises(ValueError, match="fable-week.json"):
        fable_week.load(path)
