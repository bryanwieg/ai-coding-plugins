import json
from pathlib import Path
import subprocess
import sys

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN / "scripts" / "fetch-frontiercode.py"
PAGE = PLUGIN / "tests" / "fixtures" / "frontiercode-page.html"


def run(out_dir, page):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(out_dir), "--input", str(page)],
        capture_output=True, text=True,
    )


def test_rows_from_saved_page(tmp_path):
    result = run(tmp_path, PAGE)
    assert result.returncode == 0, result.stderr
    written = json.loads((tmp_path / "frontiercode.json").read_text())
    assert written["source"] == "https://cognition.com/frontiercode"
    assert len(written["checked"]) == 10
    assert written["rows"] == [
        {"model": "Model A 1", "effort": "low", "score": 0.18, "cost_usd": 0.5, "output_tokens": 20000},
        {"model": "Model A 1", "effort": "high", "score": 0.37, "cost_usd": 1.25, "output_tokens": 45000},
        {"model": "Model B 2", "effort": "medium", "score": 0.29, "cost_usd": 0.8, "output_tokens": 30000},
    ]


def changed_page(tmp_path, old, new):
    text = PAGE.read_text()
    assert old in text
    page = tmp_path / "page.html"
    page.write_text(text.replace(old, new))
    return page


def test_changed_page_fails(tmp_path):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    no_data = changed_page(tmp_path, '\\"data\\":', '\\"results\\":')
    result = run(out_dir, no_data)
    assert result.returncode == 2
    assert "per-level objects" in result.stderr
    assert not (out_dir / "frontiercode.json").exists()

    percent = changed_page(tmp_path, '\\"new_score\\":0.37', '\\"new_score\\":37')
    result = run(out_dir, percent)
    assert result.returncode == 2
    assert "Model A 1 High: score is 37" in result.stderr
    assert not (out_dir / "frontiercode.json").exists()
