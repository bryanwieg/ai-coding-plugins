"""O5: pd.cli.claude_usage and pd.cli.usage_gate, run in this process, print the line and exit with the code of
claude-usage.py and usage_gate.py, whose lines are captured. A time of the run is named by plain()."""
import contextlib
import importlib
import io
import json
import os
import re
import time

HOUR = 60 * 60
DAY = 24 * HOUR
FUTURE = 4102444800  # 2100-01-01
# the saved status lines: file texts, then windows {key: (percent used, seconds to reset)}
TEXTS = [None, "invalid JSON", "{}", "null", '{"rate_limits": []}', '{"rate_limits": {"seven_day": null}}',
         '{"rate_limits": {"seven_day": {"resets_at": 0}}}',
         '{"rate_limits": {"seven_day": {"used_percentage": "20", "resets_at": 0}}}',
         '{"rate_limits": {"seven_day": {"used_percentage": 20, "resets_at": true}}}',
         '{"rate_limits": {"seven_day": {"used_percentage": 20, "resets_at": 1e100}}}']
WINDOWS = [{"seven_day": (20, 3.5 * DAY)}, {"seven_day": (50, 5 * DAY)}, {"five_hour": (85, HOUR)},
           {"seven_day": (92, 5 * DAY)}, {"five_hour": (95, HOUR)}, {"five_hour": (100.5, HOUR)},
           {"seven_day": (90, 8 * DAY), "five_hour": (80, HOUR)},
           {"five_hour": (12, HOUR), "seven_day": (99, -HOUR)}, {"seven_day": (99, -HOUR)}]


def pd_main(module, *argv):
    """module's main(argv) run in this process: (stdout, exit)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = importlib.import_module(module).main(list(argv))
    return out.getvalue(), code


def saved(config, text):
    path = config / "claude-usage.json"
    path.unlink(missing_ok=True)
    if text is not None:
        path.write_text(text, encoding="utf-8")
        os.utime(path, (time.time() - HOUR,) * 2)


def status_text(windows, now):
    """A saved status line's text of windows {key: (percent used, seconds to reset)} at now."""
    limits = {k: {"used_percentage": used, "resets_at": now + left} for k, (used, left) in windows.items()}
    return json.dumps({"rate_limits": limits})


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


def status_line(config, five_hour, week, mtime):
    path = config / "claude-usage.json"
    path.write_text(json.dumps({"rate_limits": {
        "five_hour": {"used_percentage": five_hour, "resets_at": FUTURE},
        "seven_day": {"used_percentage": week, "resets_at": FUTURE}}}))
    os.utime(path, (mtime, mtime))


SETUP = "; run any Claude Code request with a status line set up\n"
# claude-usage.py's (line, exit code) for each of TEXTS, then each of WINDOWS
LINES = [("no saved Claude usage file" + SETUP, 3), ("saved Claude usage file contains invalid JSON" + SETUP, 3),
         *[("missing or invalid rate_limits" + SETUP, 3)] * 3, *[("invalid weekly data" + SETUP, 3)] * 4,
         ("unable to read Claude usage data" + SETUP, 3),
         ("weekly 20% used, 50% of window elapsed (resets <time>); as of <time>; on pace\n", 0),
         ("weekly 50% used, 29% of window elapsed (resets <time>); as of <time>; ahead of pace\n", 1),
         ("5h window 85% used (resets <time>); as of <time>; ahead of pace\n", 1),
         ("weekly 92% used, 29% of window elapsed (resets <time>); as of <time>; nearly out\n", 2),
         ("5h window 95% used (resets <time>); as of <time>; nearly out\n", 2),
         ("5h window 100.5% used (resets <time>); as of <time>; nearly out\n", 2),
         (("5h window 80% used (resets <time>); weekly 90% used, 0% of window elapsed (resets <time>); as of <time>; "
           "nearly out\n"), 2),
         ("5h window 12% used (resets <time>); as of <time>; on pace\n", 0),
         ("no active Claude usage windows" + SETUP, 3)]
NONE = ("no Claude usage reading\n", 3)
FIVE96 = ("5h window 96% used, at or over 95%; resets 2100-01-01 00:00 UTC\n", 5)
WEEK96 = ("weekly 96% used, at or over 95%; resets 2100-01-01 00:00 UTC\n", 5)
WEEK95 = ("weekly 95% used, at or over 95%; resets 2100-01-01 00:00 UTC\n", 5)
UNDER95, UNDER97 = ("under 95% in both windows\n", 0), ("under 97% in both windows\n", 0)
# usage_gate.py's (line, exit code) for the saved lines (none, 96/50, 20/96), each with the five argument lists
GATE = [(NONE, UNDER95, WEEK95, NONE, UNDER97), (FIVE96, UNDER95, WEEK95, UNDER97, UNDER97),
        (WEEK96, UNDER95, WEEK95, UNDER97, UNDER97)]


def test_usage_commands_match(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    now = time.time()
    texts = [*TEXTS, *[status_text(w, now) for w in WINDOWS]]
    assert len(texts) == len(LINES)
    for text, (line, code) in zip(texts, LINES):
        saved(tmp_path, text)
        out, got = pd_main("pd.cli.claude_usage")
        assert (plain(out), got) == (line, code), text
    assert pd_main("pd.cli.claude_usage", "--help") == ("", 4)
    later = stream(tmp_path / "s.jsonl", 0.40, 0.50, "2026-12-02T23:30:00Z")
    older = stream(tmp_path / "o.jsonl", 0.10, 0.95, "2026-12-03T00:00:00Z")
    for (five_hour, week), expected in zip([(None, None), (96, 50), (20, 96)], GATE):
        saved(tmp_path, None)
        if five_hour is not None:
            status_line(tmp_path, five_hour, week, 1796252400)
        for args, line in zip([[], [later], [older], ["--limit", "97"], ["--limit", "97", older]], expected):
            assert pd_main("pd.cli.usage_gate", *args) == line, args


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


def test_screen_reading_runs_claude(tmp_path, monkeypatch, no_usage_screen):
    """The reading runs `claude -p /usage` with the entrypoint label and without CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC, and is empty when the
    command fails."""
    real = no_usage_screen
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "claude"
    stub.write_text('#!/bin/sh\n[ -z "$CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC" ] || exit 3\n'
                    '[ "$CLAUDE_CODE_ENTRYPOINT" = phased-delivery ] || exit 4\n'
                    'echo "Current week (all models): 36% used · resets Dec 10, 12pm (UTC)"\n')
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.setenv("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1")
    assert real(1796440000) == {"seven_day": (36.0, 1796904000.0)}
    stub.write_text("#!/bin/sh\nexit 1\n")
    assert real(1796440000) == {}
