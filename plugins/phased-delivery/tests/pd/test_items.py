"""The brief's items: plan-check on stage files in the old format."""
import json
import subprocess
import sys

import pytest

from test_run_throughs import PHASE, PLAN_DIR, PLUGIN, make_repo, read


@pytest.mark.xfail(strict=True, reason="01.4 adds the old-format check")
def test_old_format_named(tmp_path):
    """O4: a stage file whose kept entries hold fact fails plan-check with one old-format error saying what to rerun."""
    repo = make_repo(tmp_path)
    doc = read(repo, "01.1.json")
    old = {**doc["brief"], "kept": [{"fact": "after_run", "reason": "reads the suite"}]}
    (repo / PHASE / "01.1.json").write_text(json.dumps({**doc, "brief": old}))
    result = subprocess.run([sys.executable, PLUGIN / "scripts" / "plan-check.py", repo / PLAN_DIR, "--repo", repo],
                            capture_output=True, text=True)
    assert result.returncode == 1, result.stdout + result.stderr
    rows = [json.loads(x) for x in result.stdout.splitlines()]
    [found] = [x for x in rows if x.get("kind") == "old-format"]
    assert found["level"] == "error" and all(w in found["msg"] for w in ("kept", "fact", "rerun the outline or prepare"))
