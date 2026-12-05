"""O5: python3 -m pd.cli.claude_usage and python3 -m pd.cli.usage_gate print the line and exit with the code of
claude-usage.py and usage_gate.py."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from test_claude_usage import DAY, HOUR
from test_usage_gate import stream, status_line

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGIN / "scripts"
# test_claude_usage's saved status lines: file texts, then windows {key: (percent used, seconds to reset)}
TEXTS = [None, "invalid JSON", "{}", "null", '{"rate_limits": []}', '{"rate_limits": {"seven_day": null}}',
         '{"rate_limits": {"seven_day": {"resets_at": 0}}}',
         '{"rate_limits": {"seven_day": {"used_percentage": "20", "resets_at": 0}}}',
         '{"rate_limits": {"seven_day": {"used_percentage": 20, "resets_at": true}}}',
         '{"rate_limits": {"seven_day": {"used_percentage": 20, "resets_at": 1e100}}}']
WINDOWS = [{"seven_day": (20, 3.5 * DAY)}, {"seven_day": (50, 5 * DAY)}, {"five_hour": (85, HOUR)},
           {"seven_day": (92, 5 * DAY)}, {"five_hour": (95, HOUR)}, {"five_hour": (100.5, HOUR)},
           {"seven_day": (90, 8 * DAY), "five_hour": (80, HOUR)},
           {"five_hour": (12, HOUR), "seven_day": (99, -HOUR)}, {"seven_day": (99, -HOUR)}]


def old_main(monkeypatch, capsys, file, argv):
    """(stdout, exit code) of an old script's main, loaded from its file and run with argv."""
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(f"old_{Path(file).stem.replace('-', '_')}", SCRIPTS / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    code = module.main(argv)
    return capsys.readouterr().out, code


def pd_main(module, *argv):
    result = subprocess.run([sys.executable, "-m", module, *argv], capture_output=True, text=True,
                            env={**os.environ, "PYTHONPATH": str(PLUGIN)})
    return result.stdout, result.returncode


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


def test_usage_commands_match(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    now = time.time()
    lines = [status_text(w, now) for w in WINDOWS]
    for text in [*TEXTS, *lines]:
        saved(tmp_path, text)
        assert pd_main("pd.cli.claude_usage") == old_main(monkeypatch, capsys, "claude-usage.py",
                                                          ["claude-usage.py"]), text
    assert pd_main("pd.cli.claude_usage", "--help") == ("", 4)
    later = stream(tmp_path / "s.jsonl", 0.40, 0.50, "2026-12-02T23:30:00Z")
    older = stream(tmp_path / "o.jsonl", 0.10, 0.95, "2026-12-03T00:00:00Z")
    for five_hour, week in [(None, None), (96, 50), (20, 96)]:
        saved(tmp_path, None)
        if five_hour is not None:
            status_line(tmp_path, five_hour, week, 1796252400)
        for args in [[], [later], [older], ["--limit", "97"], ["--limit", "97", older]]:
            assert pd_main("pd.cli.usage_gate", *args) == old_main(monkeypatch, capsys, "usage_gate.py", args), args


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
    """The reading runs `claude -p /usage` without CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC, and is empty when the
    command fails."""
    real = no_usage_screen
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "claude"
    stub.write_text('#!/bin/sh\n[ -z "$CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC" ] || exit 3\n'
                    'echo "Current week (all models): 36% used · resets Dec 10, 12pm (UTC)"\n')
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.setenv("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1")
    assert real(1796440000) == {"seven_day": (36.0, 1796904000.0)}
    stub.write_text("#!/bin/sh\nexit 1\n")
    assert real(1796440000) == {}
