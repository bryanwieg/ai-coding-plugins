"""Per-tool routing: select-models available, route --tool and the models.md sections, over the plugin's table."""
import json
from itertools import product
from pathlib import Path

import pytest

from pd.cli import select_models
from pd.effects.system import Completed, Runner
from pd.rules import tiers
from pd.rules.load import NEEDS

TABLE = str(Path(__file__).resolve().parents[2] / "models.json")
CLAUDE = {"tool": "claude-code", "subagent_model_choice": "allowed",
          "models": [{"id": "haiku", "efforts": ["low", "medium", "high"]}]}


def old_shape_file(tmp_path):
    path = tmp_path / "models-available.json"
    path.write_text(json.dumps(CLAUDE))
    return str(path)


@pytest.fixture(autouse=True)
def versions(monkeypatch):
    # no test runs the real `codex --version`
    asked = []
    monkeypatch.setattr(Runner, "run", lambda self, cmd, cwd, **kw: asked.append(cmd) or Completed(0, "codex-cli 9.9\n", ""))
    return asked


def run(capsys, *argv):
    code = select_models.main(list(argv))
    return code, capsys.readouterr().out


def test_available_adds_an_entry_for_each_tool_the_table_names(tmp_path, capsys, versions):
    path = old_shape_file(tmp_path)
    assert run(capsys, "available", path, "--table", TABLE) == (0, "codex\n")
    tools = json.loads(Path(path).read_text())["tools"]
    assert tools[0] == CLAUDE
    assert versions == [["codex", "--version"]] and tools[1]["tool_version"] == "codex-cli 9.9"
    assert tools[1]["looked_up_from"].startswith("the codex rows of the models table models.json")
    assert [(e["tool"], [(m["id"], m["efforts"]) for m in e["models"]]) for e in tools[1:]] == [
        ("codex", [("gpt-6.1-terra", ["low", "medium", "high"]), ("gpt-6.2-sol", ["medium", "high"]),
                   ("gpt-6.3-astra", ["medium", "high"])])]
    assert run(capsys, "available", path, "--table", TABLE) == (0, "")


def test_route_takes_the_entry_and_rows_of_the_exact_tool(tmp_path, capsys):
    path = old_shape_file(tmp_path)
    needs = "comprehension:2,context:2,thinking:2"
    assert run(capsys, "route", path, "--role", "build", "--tool", "codex", "--table", TABLE) == (2, "")
    run(capsys, "available", path, "--table", TABLE)
    picks = {}
    for tool in ("codex", "claude-code"):
        out = run(capsys, "route", path, "--role", "build", "--needs", needs, "--tool", tool, "--table", TABLE)[1]
        picks[tool] = json.loads(out)
    assert {t: (p["tool"], p["name"], p["price_in"], p["price_out"]) for t, p in picks.items()} == {
        "codex": ("codex", "gpt-6.2-sol medium", 2, 10),
        "claude-code": ("claude-code", "haiku high", 0.1, 0.5)}
    assert picks["codex"]["price_cached_in"] == 0.1 and "price_cached_in" not in picks["claude-code"]


def test_tool_version_is_unknown_when_the_command_cannot_run(monkeypatch):
    def missing(self, cmd, cwd, **kw):
        raise FileNotFoundError(cmd[0])
    monkeypatch.setattr(Runner, "run", missing)
    assert select_models.tool_version("codex") == "unknown"


def test_codex_row_without_a_cached_input_price_is_bad_input(tmp_path, capsys):
    table = json.loads(Path(TABLE).read_text())
    row = next(r for r in table["candidates"] if r["tool"] == "codex")
    del row["price_cached_in"]
    cut = tmp_path / "models.json"
    cut.write_text(json.dumps(table))
    path = old_shape_file(tmp_path)
    assert select_models.main(["available", path, "--table", str(cut)]) == 2
    assert "price_cached_in" in capsys.readouterr().err


def test_models_md_adds_a_section_for_another_tool_the_file_offers(tmp_path, capsys):
    path = old_shape_file(tmp_path)
    out = tmp_path / "models.md"
    run(capsys, "available", path, "--table", TABLE)
    select_models.main([path, "--out", str(out), "--table", TABLE])
    assert [l for l in out.read_text().splitlines() if l.startswith("## ")] == ["## claude-code", "## codex"]
    head, claude, section = out.read_text().split("\n## ")
    assert "| Role |" not in head and "\nRows offered for claude-code:\n" in claude
    cells = [[c.strip() for c in line.strip("|").split("|")] for line in section.splitlines() if line.startswith("| build")]
    assert [c[:4] for c in cells] == [["build, needs 0", "gpt-6.1-terra", "low", "0"],
                                      ["build, needs 1", "gpt-6.1-terra", "medium", "1"],
                                      ["build, needs 2", "gpt-6.2-sol", "medium", "2"]]


def test_models_md_and_route_put_neither_tool_first(tmp_path, capsys):
    path = Path(old_shape_file(tmp_path))
    run(capsys, "available", str(path), "--table", TABLE)
    entries = json.loads(path.read_text())["tools"]
    sections = []
    for tools in (entries, entries[::-1]):
        path.write_text(json.dumps({"tools": tools}))
        sections.append(run(capsys, str(path), "--table", TABLE)[1].split("\n## ")[1:])
    assert [[s.splitlines()[0] for s in found] for found in sections] == [["claude-code", "codex"], ["codex", "claude-code"]]
    assert [s.strip() for s in sections[0]] == [s.strip() for s in sections[1][::-1]]
    with pytest.raises(SystemExit) as stopped:
        run(capsys, "route", str(path), "--role", "build", "--table", TABLE)
    assert stopped.value.code == 2


def test_equal_needs_take_equal_model_steps_on_both_tools():
    rows = json.loads(Path(TABLE).read_text())["candidates"]
    offered = {tool: [row for row in rows if row["tool"] == tool]
               for tool in ("claude-code", "codex")}
    for values in product(range(3), range(3), range(6)):
        needs = dict(zip(NEEDS, values))
        if not all(any(not row["premium"] and tiers.meets(row, needs) for row in group)
                   for group in offered.values()):
            continue
        steps = [tiers.choose(group, "build", needs, tiers.STILL, False)[0]["step"]
                 for group in offered.values()]
        assert steps[0] == steps[1], needs
