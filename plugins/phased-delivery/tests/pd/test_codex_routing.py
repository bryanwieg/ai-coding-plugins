"""Per-tool routing: select-models available, route --tool and the models.md sections, over the plugin's table."""
import json
from pathlib import Path

from pd.cli import select_models

TABLE = str(Path(__file__).resolve().parents[2] / "models.json")
CLAUDE = {"tool": "claude-code", "subagent_model_choice": "allowed",
          "models": [{"id": "haiku", "efforts": ["low", "medium", "high"]}]}


def old_shape_file(tmp_path):
    path = tmp_path / "models-available.json"
    path.write_text(json.dumps(CLAUDE))
    return str(path)


def run(capsys, *argv):
    code = select_models.main(list(argv))
    return code, capsys.readouterr().out


def test_available_adds_an_entry_for_each_tool_the_table_names(tmp_path, capsys):
    path = old_shape_file(tmp_path)
    assert run(capsys, "available", path, "--table", TABLE) == (0, "codex\n")
    tools = json.loads(Path(path).read_text())["tools"]
    assert tools[0] == CLAUDE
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


def test_models_md_adds_a_section_for_another_tool_the_file_offers(tmp_path, capsys):
    path = old_shape_file(tmp_path)
    out = tmp_path / "models.md"
    select_models.main([path, "--out", str(out), "--table", TABLE])
    assert "## codex" not in out.read_text().splitlines()
    run(capsys, "available", path, "--table", TABLE)
    select_models.main([path, "--out", str(out), "--table", TABLE])
    assert [l for l in out.read_text().splitlines() if l.startswith("## ")] == ["## codex"]
    section = out.read_text().split("\n## codex\n")[1]
    cells = [[c.strip() for c in line.strip("|").split("|")] for line in section.splitlines() if line.startswith("| build")]
    assert [c[:4] for c in cells] == [["build, needs 0", "gpt-6.1-terra", "low", "0"],
                                      ["build, needs 1", "gpt-6.1-terra", "medium", "1"],
                                      ["build, needs 2", "gpt-6.2-sol", "medium", "2"]]
