"""The watchdog's verdict: each state's reason at its exact time edge, and today's exits."""

from pd.rules.watchdog import WATCHDOG, Task, verdict

# today's defaults: CLAUDE_BUILD_TASK_STALL 1800, CLAUDE_BUILD_STALL 300, Bash's 600 s before the command stall
LIMITS = {"background": 1800.0, "command": 900.0, "model": 300.0, "hung": 1800.0}
FOREGROUND = {"t1": Task("foreground", "local_bash", "run tests", 0.0)}
BACKGROUND = {"t2": Task("background", "local_bash", "serve", 0.0), **FOREGROUND}
STOPPED = [(10.0, "make", 5.0)]


def state(**given):
    return {"tasks": {}, "heard": 0.0, "grown": 0.0, "covered": False, "quiet": {}, "stops": [], **given}


def test_verdict_table():
    # (state, seconds into the call, the reason)
    table = [
        (state(), 299.9, None),
        (state(), 300.0, "model"),
        (state(heard=100.0), 400.0, "model"),
        (state(grown=200.0), 300.0, "model"),  # command output is no progress for the model
        (state(tasks=FOREGROUND), 899.9, None),
        (state(tasks=FOREGROUND), 900.0, "command"),
        (state(tasks=FOREGROUND, grown=500.0), 1399.9, None),
        (state(tasks=FOREGROUND, grown=500.0), 1400.0, "command"),
        (state(tasks=BACKGROUND), 1799.9, None),
        (state(tasks=BACKGROUND), 1800.0, "background"),
        (state(tasks=BACKGROUND, heard=50.0, grown=100.0), 1900.0, "background"),
        (state(tasks=BACKGROUND, heard=50.0, grown=100.0), 1899.9, None),
        (state(tasks=BACKGROUND, covered=True), 5000.0, None),  # its own running command: the hung rule judges it
        (state(heard=1999.0, quiet={"01": 0.0, "02": 0.0}), 2000.0, None),  # two hung commands are stopped alone
        (state(heard=1999.0, quiet={"01": 0.0, "02": 0.0, "03": 0.0}), 2000.0, "hung"),
        (state(heard=1999.0, quiet={"01": 0.0, "02": 0.0, "03": 200.1}), 2000.0, None),
        (state(heard=1999.0, quiet={"03": 200.0}, stops=STOPPED * 2), 2000.0, "hung"),
        (state(heard=1999.0, quiet={"03": 200.0}, stops=STOPPED * 2), 1999.9, None),
        (state(heard=1999.0, quiet={"03": 200.0}, stops=STOPPED), 2000.0, None),
        (state(tasks=BACKGROUND, covered=True, heard=1999.0, quiet={"03": 200.0}, stops=STOPPED * 2), 2000.0, "hung"),
    ]
    assert [verdict(s, now, LIMITS) for s, now, _ in table] == [why for _, _, why in table]
    assert {name: row.exit for name, row in WATCHDOG.items()} == {"background": 10, "command": 7, "model": 7, "hung": 10}
