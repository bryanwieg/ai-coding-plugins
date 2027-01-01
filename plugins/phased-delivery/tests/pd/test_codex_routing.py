import json
from pathlib import Path

import pytest

from pd.cli import select_models
from pd.effects.system import Completed, Runner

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
        ("codex", [("gpt-6.2-sol", ["low", "medium", "high"]), ("gpt-6.3-astra", ["medium", "high"])])]
    assert run(capsys, "available", path, "--table", TABLE) == (0, "")


def test_models_md_adds_a_section_for_another_tool_the_file_offers(tmp_path, capsys):
    path = old_shape_file(tmp_path)
    out = tmp_path / "models.md"
    run(capsys, "available", path, "--table", TABLE)
    select_models.main([path, "--out", str(out), "--table", TABLE])
    assert [l for l in out.read_text().splitlines() if l.startswith("## ")] == ["## claude-code", "## codex"]
    head, claude, section = out.read_text().split("\n## ")
    assert "| Role |" not in head and "\nRows offered for claude-code:\n" in claude
    cells = [[c.strip() for c in line.strip("|").split("|")] for line in section.splitlines() if line.startswith("| build")]
    assert [c[:4] for c in cells] == [["build, needs 0", "gpt-6.2-sol", "low", "0"],
                                      ["build, needs 1", "gpt-6.2-sol", "medium", "1"],
                                      ["build, needs 2", "gpt-6.2-sol", "medium", "1"]]
