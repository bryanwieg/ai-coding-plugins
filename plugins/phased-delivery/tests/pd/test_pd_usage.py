"""pd.rules.usage.usage_screen on the text of `claude -p /usage`."""


SCREEN = """You are currently using your subscription to power your Claude Code usage

Current session: 74% used · resets Dec 5, 4am (UTC)
Current week (all models): 36% used · resets Dec 10, 12pm (UTC)
Current week (Fable): 5.5% used · resets Dec 10, 12:30pm (UTC)
"""


def test_usage_screen():
    from pd.rules.usage import usage_screen
    now = 1796440000  # 2026-12-05 UTC
    assert usage_screen(SCREEN, now) == {
        "five_hour": (74.0, 1796443200.0), "seven_day": (36.0, 1796904000.0), "fable_week": (5.5, 1796905800.0)}
    # a reset early in January read in late December falls in the next year
    late = usage_screen("Current week (Fable): 1% used · resets Jan 2, 9am (UTC)", now + 20 * 86400)
    assert late["fable_week"][1] > now + 20 * 86400
    assert usage_screen("Current week (Fable): 2% used · resets someday (UTC)", now) == {"fable_week": (2.0, None)}
    assert usage_screen("What's contributing to your usage?\nCouldn't load usage data", now) == {}
