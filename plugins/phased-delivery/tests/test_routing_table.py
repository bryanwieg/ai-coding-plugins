import json
from pathlib import Path
import subprocess
import sys

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN / "scripts" / "routing-table.py"
SOURCES = PLUGIN / "tests" / "fixtures" / "sources"
AA = SOURCES / "model-report.json"
FC = SOURCES / "frontiercode.json"
CANDIDATE_KEYS = {"creator", "model", "effort", "name", "released", "premium", "price_in",
                  "price_out", "levels", "ranks", "cost_rel", "time_rel"}
SOURCE_KEYS = ("score", "intelligence_index", "cost_usd", "output_tokens",
               "benchmark_run_cost_usd", "output_tokens_per_second")


def run(aa, fc, out_dir):
    return subprocess.run([sys.executable, str(SCRIPT), str(aa), str(fc), str(out_dir)],
                          capture_output=True, text=True)


def test_table_holds_no_source_values(tmp_path):
    result = run(AA, FC, tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith(" changed")
    path = tmp_path / "routing-table.json"
    text = path.read_text()
    table = json.loads(text)
    assert set(table) == {"format", "fingerprint", "checked", "attribution", "floors", "candidates"}
    assert table["floors"] == {"coding": [0.41, 0.67, 0.78], "intelligence": [0.48, 0.78, 0.83]}
    assert all(set(c) == CANDIDATE_KEYS for c in table["candidates"])
    # xhigh, the default level and Model D 4 (not in AA) are left out.
    got = {(c["model"], c["effort"]): (c["levels"]["coding"], c["levels"]["intelligence"],
                                       c["ranks"]["coding"], c["ranks"]["intelligence"],
                                       c["cost_rel"], c["time_rel"], c["premium"])
           for c in table["candidates"]}
    assert got == {
        ("Model A 1", "low"): (-1, -1, 5, 5, 1.0, 1.0, False),
        ("Model A 1", "medium"): (1, 0, 3, 4, 1.8, 1.7, False),
        ("Model A 1", "high"): (2, 1, 2, 2, 2.8, 2.4, False),
        ("Model B 2", "medium"): (0, None, 4, None, 2.1, None, True),
        ("Model B 2", "high"): (2, 2, 1, 1, 4.6, 3.8, True),
        ("Model C 3", "medium"): (None, 1, None, 2, None, None, False),
    }
    rows = json.loads(AA.read_text())["rows"] + json.loads(FC.read_text())["rows"]
    for key in SOURCE_KEYS:
        assert f'"{key}"' not in text
        for value in (r[key] for r in rows if r.get(key) is not None):
            assert str(value) not in text, (key, value)

    aa = json.loads(AA.read_text())
    later = {**aa, "checked": "2026-12-07",
             "rows": [{**r, "output_tokens_per_second": r["output_tokens_per_second"] * 1.01}
                      if r["name"] == "Model A 1 (High)" else r for r in aa["rows"]]}
    (tmp_path / "later.json").write_text(json.dumps(later))
    rerun = run(tmp_path / "later.json", FC, tmp_path)
    assert rerun.returncode == 1, rerun.stderr
    assert rerun.stdout.strip().endswith(" unchanged")
    assert path.read_text() == text


def test_bad_source(tmp_path):
    fc = json.loads(FC.read_text())
    del fc["rows"][1]["score"]
    (tmp_path / "frontiercode.json").write_text(json.dumps(fc))
    result = run(AA, tmp_path / "frontiercode.json", tmp_path)
    assert result.returncode == 2
    assert "frontiercode.json" in result.stderr and "score" in result.stderr
    assert not (tmp_path / "routing-table.json").exists()


def test_workflow_commits_only_the_table():
    workflow = (PLUGIN.parents[1] / ".github" / "workflows" / "model-report.yml").read_text()
    adds = [line.strip() for line in workflow.splitlines() if line.strip().startswith("git add")]
    assert adds == ['git add "$DIR/routing-table.json"']
    assert "cp " not in workflow
    for fetcher in ("fetch-model-report.py", "fetch-frontiercode.py"):
        assert f'python3 -I "$DIR/scripts/{fetcher}" "$RUNNER_TEMP/report"' in workflow
    assert ('routing-table.py" "$RUNNER_TEMP/report/model-report.json" '
            '"$RUNNER_TEMP/report/frontiercode.json" "$DIR"') in workflow
