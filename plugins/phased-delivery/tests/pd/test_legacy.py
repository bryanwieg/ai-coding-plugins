"""The bridge returns plan-check.py's own text: the packet, the pack, the rendering and the phase check."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

from pd.effects.legacy import PLAN_CHECK, Legacy
from pd.effects.system import Runner

STAGE = Path(__file__).parent / "fixtures" / "plan" / "01-one" / "01.1.json"
PHASE = {"brief": dict(role="r", why="w", how="h", before="b.", after="a.", assumptions=[], test_budget="1", notes=[]), "record": {}}


def test_bridge(tmp_path):
    plan, legacy = tmp_path / "plan", Legacy(Runner())
    shutil.copytree(STAGE.parents[1], plan)
    (plan / "01-one" / "phase.json").write_text(json.dumps(PHASE))
    subprocess.run("git init -q && git add -A && git -c user.name=t -c user.email=t@t commit -qm base", shell=True,
                   cwd=tmp_path, check=True, capture_output=True)
    old = lambda *a: subprocess.run([sys.executable, PLAN_CHECK, str(plan), "--repo", str(tmp_path), *a],
                                    capture_output=True, text=True)
    assert legacy.packet(str(plan), "01.1", str(tmp_path)) == old("--packet", "01.1").stdout
    assert legacy.pack(str(plan), ["01.1"], str(tmp_path), "HEAD") == old("--pack", "01.1", "--base", "HEAD").stdout
    (plan / "01-one" / "01.1.json").write_text("{")
    r = old("--phase", "01")
    assert legacy.check_phase(str(plan), str(tmp_path), "01") == (1, (r.stdout + r.stderr).strip().splitlines())
    shutil.copy(STAGE, plan / "01-one")
    assert sorted(legacy.render_plan(str(plan))) == [str(plan / "01-one" / "phase.md"), str(plan / "plan.md")]
