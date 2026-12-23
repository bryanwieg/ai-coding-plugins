"""The run's tools object: what it reads about Claude from a stub `claude`, the status line file and the call streams."""

import datetime
import json
import os
from pathlib import Path

import pytest

from pd.effects import usage
from pd.effects.fakes import FakeClock
from pd.services.tools import RunTools

TABLE = Path(__file__).resolve().parents[1] / "fixtures" / "models.json"
OFFERED = {"tool": "claude-code", "subagent_model_choice": "allowed",
           "models": [{"id": "claude-opus-5-5", "efforts": ["low", "medium", "high"]}]}


def utc(day, hour, minute=0):
    return datetime.datetime(2026, 12, day, hour, minute, tzinfo=datetime.UTC).timestamp()


NOW = utc(21, 23)


@pytest.fixture
def run_tools(tmp_path, monkeypatch):
    monkeypatch.delenv("AI_CLAUDE", raising=False)
    monkeypatch.delenv("AI_CODEX", raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    (tmp_path / "models-available.json").write_text(json.dumps(OFFERED))
    return RunTools(str(tmp_path / "models-available.json"), str(TABLE), str(tmp_path / "work"), FakeClock(NOW))


@pytest.fixture
def stub_claude(tmp_path, monkeypatch, no_usage_screen, no_claude_sign_in):
    """Puts a `claude` on PATH with the given sign-in answer and /usage text; returns the file it logs its calls to."""
    def put(signed_in, screen=""):
        log = tmp_path / "claude-calls"
        (tmp_path / "screen").write_text(screen)
        script = tmp_path / "claude"
        script.write_text(f'#!/bin/sh\necho "$*" >> "{log}"\n'
                          f'if [ "$1" = auth ]; then echo \'{{"loggedIn": {json.dumps(signed_in)}}}\'; '
                          f'exit {0 if signed_in else 1}; fi\ncat "{tmp_path / "screen"}"\n')
        script.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setattr(usage, "screen_reading", no_usage_screen)
        monkeypatch.setattr(usage, "claude_sign_in", no_claude_sign_in)
        return log
    return put


def test_claude_usage_text_gives_the_windows_and_the_limit(run_tools, stub_claude):
    stub_claude(True, "Current session: 100% used · 3h 4m of 5h · resets Dec 22, 1:40am (UTC)\n"
                      "Current week (all models): 14% used · day 5 of 7 · resets Dec 24, 12pm (UTC)\n"
                      "Current week (Fable): 3% used · day 5 of 7 · resets Dec 24, 12pm (UTC)\n")
    claude = run_tools.status()["claude-code"]
    assert claude.windows.get("five_hour") == (100.0, utc(22, 1, 40))
    assert claude.windows.get("seven_day") == (14.0, utc(24, 12))
    assert run_tools.week()[2] == 3.0
    assert claude.until == utc(22, 1, 40)


def test_a_window_the_newest_reading_lacks_comes_from_an_older_one(tmp_path, run_tools):
    saved = tmp_path / "claude-usage.json"
    saved.write_text(json.dumps({"rate_limits": {
        "five_hour": {"used_percentage": 40, "resets_at": utc(22, 1)},
        "seven_day": {"used_percentage": 30, "resets_at": utc(24, 12)}}}))
    os.utime(saved, (NOW - 100, NOW - 100))
    stream = tmp_path / "work" / "call" / "stream.jsonl"
    stream.parent.mkdir(parents=True)
    stream.write_text(json.dumps({
        "type": "rate_limit_event",
        "written_at": datetime.datetime.fromtimestamp(NOW - 10, datetime.UTC).isoformat(),
        "rate_limit_info": {"unifiedWindows": {"five_hour": {"utilization": 0.1, "resetsAt": utc(22, 2)}}}}) + "\n")
    claude = run_tools.status()["claude-code"]
    assert claude.windows.get("five_hour") == (10.0, utc(22, 2))
    assert claude.windows.get("seven_day") == (30.0, utc(24, 12))
    assert run_tools.week()[:2] == (30.0, utc(24, 12))


@pytest.mark.parametrize("off, signed_in, reason", [
    (True, True, "off"),
    (False, False, "signed-out"),
])
def test_claude_that_is_off_or_signed_out_is_not_asked_for_usage(monkeypatch, run_tools, stub_claude,
                                                                 off, signed_in, reason):
    log = stub_claude(signed_in)
    if off:
        monkeypatch.setenv("AI_CLAUDE", "off")
    claude = run_tools.status()["claude-code"]
    if off:
        run_tools.week()
    assert claude.reason == reason
    if off:
        assert not log.exists()


@pytest.mark.parametrize("resets_at, until", [
    (NOW - 1, NOW + 900), (NOW, NOW + 900), (None, NOW + 900), (float("nan"), NOW + 900), (float("inf"), NOW + 900),
    (NOW + 3600, NOW + 3600),
], ids=["passed", "now", "absent", "not-a-number", "infinite", "future"])
def test_a_usage_refusal_holds_the_tool_until_a_usable_return_time(run_tools, stub_claude, resets_at, until):
    stub_claude(True)
    run_tools.mark_out("claude-code", "exhausted", resets_at)
    assert run_tools.status()["claude-code"].until == until


def limit_event(status, **windows):
    return json.dumps({"type": "rate_limit_event",
                       "rate_limit_info": {"status": status, "unifiedWindows": windows}}) + "\n"


FULL = {"utilization": 1, "resetsAt": NOW + 3600}
AFTER = (json.dumps({"type": "result", "result": "no rate_limit_event here"}) + "\nnot json\n"
         + '{"type": "rate_limit_event", "rate_li')


@pytest.mark.parametrize("stream, refused", [
    (limit_event("rejected", five_hour=FULL) + AFTER, ("exhausted", NOW + 3600)),
    (limit_event("rejected"), ("exhausted", None)),
    (limit_event("rejected", five_hour={"utilization": 1}), ("exhausted", None)),
    (limit_event("rejected", five_hour={"utilization": "full", "resetsAt": NOW + 7200}, seven_day=FULL), ("exhausted", NOW + 3600)),
    (limit_event("rejected", five_hour=FULL) + limit_event("allowed"), None),
    (json.dumps({"type": "result", "result": "You've hit your usage limit."}) + "\n", None),
], ids=["noise-after", "no-windows", "no-reset", "broken-window", "later-allowed", "printed-phrase"])
def test_a_failed_claude_call_is_a_usage_refusal_only_by_its_last_typed_event(tmp_path, monkeypatch, stream, refused):
    monkeypatch.setattr(usage, "claude_sign_in", lambda: None)
    (tmp_path / "stream.jsonl").write_text(stream)
    found = usage.tool_refusal("claude-code", 1, str(tmp_path))
    assert (found and (found["reason"], found["resets_at"])) == refused

