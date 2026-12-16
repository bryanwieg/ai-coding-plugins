"""O5: pd.cli.claude_usage and pd.cli.usage_gate, run in this process, print the line and exit with the code of
claude-usage.py and usage_gate.py, whose lines are captured. A time of the run is named by plain()."""
import json
import os
import re
import time

HOUR = 60 * 60
DAY = 24 * HOUR
FUTURE = 4102444800  # 2100-01-01


def saved(config, text):
    path = config / "claude-usage.json"
    path.unlink(missing_ok=True)
    if text is not None:
        path.write_text(text, encoding="utf-8")
        os.utime(path, (time.time() - HOUR,) * 2)


def plain(text):
    """text with the times of the run named; the gate's 2100 reset is fixed."""
    return re.sub(r"\b(?!2100-01-01 00:00)\d{4}-\d\d-\d\d \d\d:\d\d UTC", "<time>", text)


def stream(path, utilization_5h, utilization_week, written, status="allowed"):
    event = {"type": "rate_limit_event", "written_at": written,
             "rate_limit_info": {"status": status, "unifiedWindows": {
                 "five_hour": {"utilization": utilization_5h, "resetsAt": FUTURE},
                 "seven_day": {"utilization": utilization_week, "resetsAt": FUTURE}}}}
    path.write_text(json.dumps({"type": "system"}) + "\n" + json.dumps(event) + "\n")
    return str(path)


UNDER95, UNDER97 = ("under 95% in both windows\n", 0), ("under 97% in both windows\n", 0)


SCREEN = """You are currently using your subscription to power your Claude Code usage

Current session: 74% used · resets Dec 5, 4am (UTC)
Current week (all models): 36% used · resets Dec 10, 12pm (UTC)
Current week (Fable): 5.5% used · resets Dec 10, 12:30pm (UTC)
"""


def test_usage_screen():
    from pd.rules.usage import usage_screen
    now = 1796440000  # 2026-12-05 UTC
    assert usage_screen(SCREEN, now) == {"seven_day": (36.0, 1796904000.0), "fable_week": (5.5, 1796905800.0)}
    # a reset early in January read in late December falls in the next year
    late = usage_screen("Current week (Fable): 1% used · resets Jan 2, 9am (UTC)", now + 20 * 86400)
    assert late["fable_week"][1] > now + 20 * 86400
    assert usage_screen("Current week (Fable): 2% used · resets someday (UTC)", now) == {"fable_week": (2.0, None)}
    assert usage_screen("What's contributing to your usage?\nCouldn't load usage data", now) == {}
