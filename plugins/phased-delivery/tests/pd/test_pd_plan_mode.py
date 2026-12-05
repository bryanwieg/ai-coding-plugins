"""O4: python3 -m pd.cli.plan_mode sketch, locate, score and rescore print and exit as plan-mode.py does."""

import json
from pathlib import Path
import subprocess
import sys

import test_plan_mode as mode_tests

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "plan-mode.py"
EXISTING = [{"kind": "function", "name": "check_rate", "shape": "check_rate(addr)", "path": "app/ratelimit.py"}]
# the old plan-mode.py body's summaries and exits on inputs(), captured before it went
OLD = [
    ({"mode": None, "low": 4, "high": 20, "parts": [{"title": "rate", "low": 4, "high": 20, "reach_files": [
        "app/views.py", "docs.md", "locate.json", "score.json"]}],
      "reasons": ["direct to full: locate and read before deciding"]}, 0),
    ({"located": [{"term": "check_rate", "files": ["app/ratelimit.py", "app/views.py", "docs.md", "docs/plan/plan.json",
                                                   "score.json", "sketch.json"], "more": 0},
                  {"term": "views", "files": ["app/views.py"], "more": 0}]}, 0),
    ({"mode": "direct", "total": 4, "parts": [{"title": "rate", "weight": 2, "size": 1, "reach": 2, "score": 4,
                                               "reach_files": ["app/views.py", "docs.md", "locate.json", "sketch.json"]}],
      "reasons": []}, 0),
    ({"mode": "quick", "total": 9.0, "parts": [
        {"title": "01.1 t", "weight": 0.5, "size": 2, "reach": 1, "score": 1.0, "kind": "new", "reach_files": []},
        {"title": "01.2 t", "weight": 2, "size": 2, "reach": 2, "score": 8, "kind": "interface",
         "reach_files": ["app/views.py", "docs.md", "locate.json", "score.json", "sketch.json"]}], "reasons": []}, 0),
]


def inputs(root):
    """The sketch, terms, form and plan of the moved tests, written under root, each with its subcommand."""
    mode_tests.plan(root, [mode_tests.st(1, [("app/new.py", "create")]), mode_tests.st(2, [("app/ratelimit.py", "edit")])],
                    EXISTING)
    files = {"sketch": mode_tests.sketch(lines="unsure"), "locate": {"request": "r", "terms": ["check_rate", "views"]},
             "score": mode_tests.form()}
    for cmd, data in files.items():
        (root / f"{cmd}.json").write_text(json.dumps(data))
    return [(cmd, root / f"{cmd}.json") for cmd in files] + [("rescore", root / "docs" / "plan")]


def test_same_mode_output(tmp_path):
    runs = [subprocess.run([sys.executable, str(SCRIPT), cmd, str(path), "--repo", str(tmp_path)],
                           capture_output=True, text=True) for cmd, path in inputs(tmp_path)]
    assert [(p.stdout, p.returncode) for p in runs] == [(json.dumps({"summary": s}) + "\n", code) for s, code in OLD]
