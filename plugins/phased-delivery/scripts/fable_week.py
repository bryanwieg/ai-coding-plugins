"""The week's Fable record: each Fable call charged in weekly percent, and the room the next call may take.

Usage readings are whole percents and one call moves the week by less than one, so a call is charged its
dollar cost times a learned weekly percent per dollar and Fable weight; the assessment relearns both.
"""

import json
import os
from pathlib import Path
import time

WEEK_PERCENT = 50.0  # Fable may use at most half the week
PLANS_A_WEEK = 1.75 * 7
PLAN_PERCENT = WEEK_PERCENT / PLANS_A_WEEK
MIN_CALL_USD = 3.50  # one Fable medium review cost $3.61; room for less is none
START_RATES = {"percent_per_usd": 0.10, "fable_weight": 1.4}
RECORD_KEYS = ("resets_at", "used", "rates", "calls")


def new_week(resets_at, rates):
    return {"resets_at": resets_at, "used": 0.0, "rates": dict(rates), "calls": []}


def read(path):
    file = Path(path)
    if not file.exists():
        return None
    try:
        record = json.loads(file.read_text())
    except ValueError as e:
        raise ValueError(f"{path}: the Fable week record is not valid JSON: {e}") from e
    missing = [k for k in RECORD_KEYS if not isinstance(record, dict) or k not in record]
    if missing:
        raise ValueError(f"{path}: the Fable week record has no key {missing[0]}")
    return record


def load(path, resets_at=None):
    record = read(path)
    week = current(record, resets_at)
    # a reset time first known now is kept, so a week created by a charge can end
    if resets_at is not None and week != record:
        save(path, week)
    return week


def current(record, resets_at):
    if record is None:
        return new_week(resets_at, START_RATES)
    if record["resets_at"] is None:
        return {**record, "resets_at": resets_at}
    if record["resets_at"] <= time.time():
        return new_week(resets_at, record["rates"])
    return record


def stored(path):
    """The record as the file holds it: a charge or new rates never start a week, only load does."""
    return read(path) or new_week(None, START_RATES)


def save(path, record):
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_name(file.name + ".tmp")
    temp.write_text(json.dumps(record, indent=2) + "\n")
    # a run stopped mid-write must not leave a record that no later run can read
    os.replace(temp, file)


def room(record, plan, plan_phases, phase):
    phase_used = sum(c["percent"] for c in record["calls"] if c["plan"] == plan and c["phase"] == phase)
    left = min(WEEK_PERCENT - record["used"], PLAN_PERCENT / plan_phases - phase_used)
    return max(0.0, left)


def percent_per_usd(record):
    return record["rates"]["percent_per_usd"] * record["rates"]["fable_weight"]


def cap_usd(record, room):
    dollars = room / percent_per_usd(record)
    return dollars if dollars >= MIN_CALL_USD else 0.0


def charge(path, call):
    record = stored(path)
    percent = call["cost"] * percent_per_usd(record)
    charged = {**record, "used": record["used"] + percent, "calls": [*record["calls"], {**call, "percent": percent}]}
    save(path, charged)
    return charged


def set_rates(path, percent_per_usd, fable_weight):
    record = stored(path)
    save(path, {**record, "rates": {"percent_per_usd": percent_per_usd, "fable_weight": fable_weight}})
