"""The per-build split: the tool each build or fix runs on, the feed lines that say why, and the report's count."""

from types import SimpleNamespace

import pytest

from pd.effects import usage
from pd.effects.fakes import FakeClock
from pd.render.report import builds_line
from pd.services import calls, split, tools
from pd.services.run_context import Halt

NOW = 1_000_000.0
HALF = NOW + 9000  # half of a five-hour window left
CLAUDE, CODEX = "claude-code", "codex"
ROWS = {CLAUDE: [{"tool": CLAUDE, "model": "opus", "effort": "high"}],
        CODEX: [{"tool": CODEX, "model": "gpt", "effort": "low"}]}


def run_split(monkeypatch, *, env=None, build_tool=None, entry=True, reading=(None, None), last=None, pinned=None):
    """build_split's answer, or the Halt it raises, for Claude at 60% used with half its window left, Codex's reading
    (reason, used percent) and the stage's last attempt tool."""
    monkeypatch.delenv("AI_CODEX", raising=False)
    monkeypatch.delenv("AI_CLAUDE", raising=False)
    if env:
        monkeypatch.setenv("AI_CODEX", env)
    reason, used = reading
    monkeypatch.setattr(split, "_codex_entry", lambda ctx: entry)
    monkeypatch.setattr(split, "_rows", lambda ctx, tool: ROWS[tool])
    monkeypatch.setattr(tools, "offered_rows", lambda available, table, tool: ROWS[tool])
    monkeypatch.setattr(usage, "status_line_reading", lambda: (NOW, {"five_hour": (60, HALF)}))
    monkeypatch.setattr(usage, "codex_reading", lambda now: (reason, {} if used is None else {"five_hour": (used, HALF)}))
    attempts = [] if last is None else [{"tool": last}]
    monkeypatch.setattr(split, "read_stages", lambda ctx: {"01.1": {"record": {"attempts": attempts}}})
    ctx = SimpleNamespace(settings={"build_tool": build_tool} if build_tool else {}, clock=FakeClock(NOW),
                          plan_dir="p", routing=SimpleNamespace(table="t"),
                          tools=tools.RunTools("a", "t", "w", FakeClock(NOW)))
    return split.build_split(ctx, "01.1", pinned)


def shown(answer):
    """(tool, reason, and the split record's deciding fields or None); a Halt's reason for a halt."""
    if isinstance(answer, Halt):
        return answer.reason
    tool, record, reason = answer
    fields = record and (record["figures"], record["override"], record["kept"], record["unavailable"])
    return tool, reason, fields


@pytest.mark.parametrize("kwargs, expected", [
    # Codex under its pace takes the build; over it, Claude does
    ({"reading": (None, 20)}, (CODEX, None, ({CLAUDE: 10.0, CODEX: -30.0}, False, False, None))),
    ({"reading": (None, 80)}, (CLAUDE, None, ({CLAUDE: 10.0, CODEX: 30.0}, False, False, None))),
    # a stage keeps the tool of its last attempt while that tool can run
    ({"reading": (None, 20), "last": CLAUDE}, (CLAUDE, None, ({CLAUDE: 10.0, CODEX: -30.0}, False, True, None))),
    # a window at 95% leaves Claude the only candidate, though the stage's last attempt was Codex
    ({"reading": (None, 96), "last": CODEX}, (CLAUDE, "at-limit", ({CLAUDE: 10.0, CODEX: 46.0}, False, False, "at-limit"))),
    # build.json and stage_pairs force Codex whatever the figures
    ({"reading": (None, 80), "build_tool": CODEX}, (CODEX, None, ({CLAUDE: 10.0, CODEX: 30.0}, True, False, None))),
    ({"reading": (None, 80), "pinned": "gpt low"}, (CODEX, None, ({CLAUDE: 10.0, CODEX: 30.0}, True, False, None))),
    # today's behaviour: Claude with no record
    ({"build_tool": CLAUDE, "reading": (None, 20)}, (CLAUDE, None, None)),
    ({"entry": False}, (CLAUDE, None, None)),
    ({"env": "off"}, (CLAUDE, "off", None)),
    ({"reading": ("signed-out", None)}, (CLAUDE, "signed-out", None)),
    # build_tool codex with Codex off builds on Claude, recorded as an override with no Codex figure
    ({"build_tool": CODEX, "reading": ("signed-out", None)}, "codex-unavailable"),
    ({"env": "off", "build_tool": CODEX}, (CLAUDE, "off", ({CLAUDE: 10.0, CODEX: None}, True, False, "off"))),
])
def test_build_split_picks_tool(monkeypatch, kwargs, expected):
    try:
        answer = run_split(monkeypatch, **kwargs)
    except Halt as halt:
        answer = halt
    assert shown(answer) == expected


def test_feed_says_unavailable_once_and_the_split_line_names_its_key(monkeypatch):
    said, routed = [], []
    answers = iter([(CLAUDE, None, "signed-out"), (CLAUDE, None, "signed-out"), (CLAUDE, None, "cannot-run"),
                    (CLAUDE, None, "off"), (CODEX, {"tool": CODEX}, None)])
    monkeypatch.setattr(calls, "build_split", lambda ctx, sid, pinned: next(answers))
    monkeypatch.setattr(calls, "say", said.append)
    monkeypatch.setattr(calls, "stage_load", lambda *a: {"needs": {}, "dims": {"change_lines": 1}})
    monkeypatch.setattr(calls, "phase_record", lambda ctx: {"start_commit": "c"})
    monkeypatch.setattr(calls, "prompt_tokens", lambda text: 1)
    untils = iter([None, NOW])
    run_tools = SimpleNamespace(status=lambda: {CODEX: tools.ToolStatus(None, next(untils), {})})
    ctx = SimpleNamespace(git=None, tools=run_tools, routing=SimpleNamespace(
        premium_cap=lambda: 1.0, route=lambda *args: routed.append(args) or {"tool": args[-1] if len(args) > 3 else CLAUDE}))
    pairs = [calls.stage_pair(ctx, "01.1", {}, [], {}) for _ in range(5)]
    assert said == ["codex unavailable: signed-out; fix: codex login --device-auth",
                    "codex unavailable: cannot-run; returns 1970-01-12 13:46 UTC; "
                    "fix: codex logout && codex login --device-auth"]
    assert [len(args) for args in routed] == [3, 3, 3, 3, 4]
    assert [("split" in p) for p in pairs] == [False, False, False, False, True]


    for pins, key in [({"stage_pairs": {"01.1": "gpt low"}, "build_tool": CODEX}, "stage_pairs"),
                      ({"build_tool": CODEX}, "build_tool")]:
        said.clear()
        pair = {"split": {"tool": CODEX, "figures": {CLAUDE: 10.0, CODEX: None}, "override": True, "kept": False}}
        calls._say_split(SimpleNamespace(settings=pins), "01.1", pair)
        assert said == [f"stage 01.1: build on codex: claude-code 10, codex none; override build.json {key}"]


def test_report_counts_builds_and_fixes_by_tool():
    stages = {"01.1": {"record": {"attempts": [{"tool": CODEX}, {"tool": CODEX}, {"tool": CLAUDE}]}},
              "01.2": {"record": {"attempts": [{"tool": CLAUDE}]}}, "01.3": {"record": {}}}
    assert builds_line(stages) == "Builds: claude-code 2, codex 2"
