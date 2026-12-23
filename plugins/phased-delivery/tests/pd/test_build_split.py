"""The per-build split: the tool each build or fix runs on, the feed lines that say why, and the report's count."""

from types import SimpleNamespace

import pytest

from pd.effects import usage
from pd.effects.fakes import FakeClock
from pd.render.report import builds_line
from pd.rules.split import choice_line
from pd.services import calls, split, tools
from pd.services.run_context import Halt

NOW = 1_000_000.0
HALF = NOW + 9000  # half of a five-hour window left
CLAUDE, CODEX = "claude-code", "codex"


def run_split(monkeypatch, *, env=None, claude_off=False, claude_used=60, build_tool=None, entry=True,
              reading=(None, None), codex_reset=HALF, codex_cost=1.1, last=None, pinned=None, role="build"):
    monkeypatch.delenv("AI_CODEX", raising=False)
    monkeypatch.delenv("AI_CLAUDE", raising=False)
    if env:
        monkeypatch.setenv("AI_CODEX", env)
    if claude_off:
        monkeypatch.setenv("AI_CLAUDE", "off")
    reason, used = reading
    rows = {CLAUDE: [{"tool": CLAUDE, "model": "opus", "effort": "high", "cost": 22}]}
    if entry:
        rows[CODEX] = [{"tool": CODEX, "model": "gpt", "effort": "low", "cost": codex_cost}]

    def offered_rows(available, table, tool):
        if tool not in rows:
            raise ValueError(f"{available}: no entry for tool {tool}")
        return rows[tool]

    monkeypatch.setattr(split, "offered_rows", offered_rows)
    monkeypatch.setattr(tools, "offered_rows", offered_rows)
    monkeypatch.setattr(usage, "status_line_reading", lambda: (NOW, {"five_hour": (claude_used, HALF)}))
    windows = {} if used is None else {"five_hour": (used, codex_reset)}
    monkeypatch.setattr(usage, "codex_reading", lambda now: (reason, windows))
    clock = FakeClock(NOW)
    ctx = SimpleNamespace(settings={"build_tool": build_tool} if build_tool else {}, clock=clock,
                          plan_dir="p", routing=SimpleNamespace(table="t"),
                          tools=tools.RunTools("a", "t", "w", clock))
    return split.choose_tool(ctx, role, pinned, last, "01:01.1")


def shown(answer):
    """The tool, Codex's reason and the split's deciding fields, or the halt reason and detail."""
    if isinstance(answer, Halt):
        return answer.reason, answer.detail
    tool, record = answer
    assert record["tool"] == tool
    fields = record["figures"], record["override"], record["kept"], record["unavailable"]
    return tool, (record["unavailable"] or {}).get(CODEX), fields


@pytest.mark.parametrize("kwargs, expected", [
    # Codex under its pace takes the build; over it, Claude does
    ({"reading": (None, 20)}, (CODEX, None, ({CLAUDE: 10.0, CODEX: -30.0}, False, False, None))),
    ({"reading": (None, 80)}, (CLAUDE, None, ({CLAUDE: 10.0, CODEX: 30.0}, False, False, None))),
    ({"reading": (None, 50), "codex_reset": NOW + 10800, "codex_cost": 24},
     (CODEX, None, ({CLAUDE: 10.0, CODEX: 10.0}, False, False, None))),
    ({"reading": (None, 70), "codex_reset": NOW + 7200},
     (CLAUDE, None, ({CLAUDE: 10.0, CODEX: 10.0}, False, False, None))),
    ({"reading": (None, 60)}, (CODEX, None, ({CLAUDE: 10.0, CODEX: 10.0}, False, False, None))),
    ({"reading": (None, 60), "codex_cost": 24}, (CLAUDE, None, ({CLAUDE: 10.0, CODEX: 10.0}, False, False, None))),
    # a stage keeps the tool of its last attempt while that tool can run
    ({"reading": (None, 20), "last": CLAUDE}, (CLAUDE, None, ({CLAUDE: 10.0, CODEX: -30.0}, False, True, None))),
    ({"reading": (None, 80), "last": CODEX}, (CODEX, None, ({CLAUDE: 10.0, CODEX: 30.0}, False, True, None))),
    # a window at 95% leaves Claude the only candidate, though the stage's last attempt was Codex
    ({"reading": (None, 96), "last": CODEX},
     (CLAUDE, "at-limit", ({CLAUDE: 10.0, CODEX: 46.0}, False, False, {CODEX: "at-limit"}))),
    ({"reading": (None, 80), "claude_used": 96, "last": CLAUDE},
     (CODEX, None, ({CLAUDE: 46.0, CODEX: 30.0}, False, False, {CLAUDE: "at-limit"}))),
    # Preferences take precedence over the figures and the held tool.
    ({"reading": (None, 80), "build_tool": CODEX}, (CODEX, None, ({CLAUDE: 10.0, CODEX: 30.0}, True, False, None))),
    ({"reading": (None, 80), "pinned": "gpt low", "last": CLAUDE, "build_tool": CLAUDE},
     (CODEX, None, ({CLAUDE: 10.0, CODEX: 30.0}, True, False, None))),
    ({"build_tool": CLAUDE, "reading": (None, 20)}, (CLAUDE, None, ({CLAUDE: 10.0, CODEX: -30.0}, True, False, None))),
    ({"build_tool": CLAUDE, "reading": (None, 20), "role": "review"},
     (CODEX, None, ({CLAUDE: 10.0, CODEX: -30.0}, False, False, None))),
    ({"entry": False}, (CLAUDE, "no-row", ({CLAUDE: 10.0, CODEX: None}, False, False, {CODEX: "no-row"}))),
    ({"env": "off"}, (CLAUDE, "off", ({CLAUDE: 10.0, CODEX: None}, False, False, {CODEX: "off"}))),
    ({"reading": ("signed-out", None)},
     (CLAUDE, "signed-out", ({CLAUDE: 10.0, CODEX: None}, False, False, {CODEX: "signed-out"}))),
    ({"build_tool": CODEX, "reading": ("signed-out", None)},
     (CLAUDE, "signed-out", ({CLAUDE: 10.0, CODEX: None}, True, False, {CODEX: "signed-out"}))),
    ({"env": "off", "build_tool": CODEX}, (CLAUDE, "off", ({CLAUDE: 10.0, CODEX: None}, True, False, {CODEX: "off"}))),
    ({"claude_off": True, "pinned": "opus high", "reading": (None, 80)},
     (CODEX, None, ({CLAUDE: None, CODEX: 30.0}, True, False, {CLAUDE: "off"}))),
    ({"claude_used": 96, "reading": (None, 96), "codex_reset": NOW + 8000},
     (CODEX, None, ({CLAUDE: pytest.approx(1.55), CODEX: 0.0}, False, False, {CLAUDE: "at-limit"}))),
    ({"claude_off": True, "reading": ("signed-out", None)},
     ("no-tool", ("claude-code unavailable: off; fix: unset AI_CLAUDE | "
                  "codex unavailable: signed-out; fix: codex login --device-auth"))),
])
def test_build_split_picks_tool(monkeypatch, capsys, kwargs, expected):
    try:
        answer = run_split(monkeypatch, **kwargs)
    except Halt as halt:
        answer = halt
    assert shown(answer) == expected
    feed = capsys.readouterr().err.splitlines()
    if kwargs.get("claude_used") == 96 and kwargs["reading"] == (None, 96):
        assert len(feed) == 2
        assert "claude-code unavailable: at-limit; returns" in feed[0]
        assert "codex unavailable: at-limit; returns" in feed[0]
    elif not isinstance(answer, Halt):
        assert len(feed) == sum(reason != "off" for reason in (answer[1]["unavailable"] or {}).values())
    else:
        assert not feed


def test_feed_says_unavailable_once_and_the_split_line_names_its_key(monkeypatch):
    said, routed = [], []
    answers = iter([("signed-out", None), ("signed-out", None), ("cannot-run", NOW), ("off", None), (None, None)])
    monkeypatch.setattr(split, "say", said.append)
    monkeypatch.setattr(split, "tool_rows", lambda ctx: {
        CLAUDE: [{"model": "opus", "effort": "high", "cost": 22}],
        CODEX: [{"model": "gpt", "effort": "low", "cost": 1}],
    })
    monkeypatch.setattr(calls, "tool_rows", split.tool_rows)
    monkeypatch.setattr(calls, "read_stages", lambda ctx: {"01.1": {"record": {"attempts": [{"tool": CLAUDE}]}}})
    monkeypatch.setattr(calls, "stage_load", lambda *a: {"needs": {}, "dims": {"change_lines": 1}})
    monkeypatch.setattr(calls, "phase_record", lambda ctx: {"start_commit": "c"})
    monkeypatch.setattr(calls, "phase_number", lambda ctx: "01")
    monkeypatch.setattr(calls, "prompt_tokens", lambda text: 1)
    run_tools = SimpleNamespace(status=lambda: {
        CLAUDE: tools.ToolStatus(None, None, {}), CODEX: tools.ToolStatus(*next(answers), {})})
    ctx = SimpleNamespace(git=None, tools=run_tools, clock=FakeClock(NOW), settings={"build_tool": CODEX},
                          routing=SimpleNamespace(route=lambda *args: routed.append(args) or {"tool": args[-1]}))
    pairs = [calls.stage_pair(ctx, "01.1", {}, [], {"pinned": "gpt low"} if i < 4 else {}) for i in range(5)]
    assert said == ["codex unavailable: signed-out; fix: codex login --device-auth",
                    ("codex unavailable: cannot-run; returns 1970-01-12 13:46 UTC; "
                     "fix: codex logout && codex login --device-auth")]
    assert [args[-1] for args in routed] == [CLAUDE] * 4 + [CODEX]
    assert all("pinned" not in args[2] for args in routed)
    assert all(p["split"]["tool"] == p["tool"] and p["load"]["dims"]["change_lines"] == 1 for p in pairs)
    lines = [choice_line("build-01.1", p["split"], p["preference"]) for p in pairs]
    assert lines[0] == ("build-01.1 on claude-code: claude-code none, codex none; "
                        "build.json stage_pairs passed over: codex signed-out")
    assert lines[-1] == "build-01.1 on codex: claude-code none, codex none; override build.json build_tool"


def test_report_counts_builds_and_fixes_by_tool():
    stages = {"01.1": {"record": {"attempts": [{"tool": CODEX}, {"tool": CODEX}, {"tool": CLAUDE}]}},
              "01.2": {"record": {"attempts": [{"tool": CLAUDE}]}}, "01.3": {"record": {}}}
    assert builds_line(stages) == "Builds: claude-code 2, codex 2"
