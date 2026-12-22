from pd.render.report import report


def test_phase_report_counts_calls_by_tool_including_legacy_runs():
    runs = [{"stage": "review"}, {"stage": "review", "tool": "codex"}]
    lines = report({}, {"runs": runs}, [], None, None)
    assert [line for line in lines if line.startswith("Calls:")] == ["Calls: claude-code 1, codex 1"]
