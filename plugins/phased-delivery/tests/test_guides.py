import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "skills" / "plan-in-phases" / "model-selection.md"
DRIVER = ROOT / "scripts" / "run-phase.py"


def test_model_selection_leaves_the_loop_to_the_driver():
    text = " ".join(GUIDE.read_text().split())
    session_loop = ["the implementer runs", "re-scores at", "At dispatch, re-score",
                    "retry it with `route --down", "rerun it with `route --up",
                    "**Stop and report:**", "stop and report, with the cause", "review pending"]
    assert [p for p in session_loop if p in text] == []
    named = set(re.findall(r"`([a-z]+-[a-z-]+)`", text)) & {"models-stale", "revise-capped", "builder-stopped"}
    halts = set(re.findall(r'"([a-z]+-[a-z-]+)"', DRIVER.read_text()))
    assert named == {"models-stale", "revise-capped", "builder-stopped"} <= halts


@pytest.mark.xfail(strict=True, reason="guides still describe levels as phase kinds")
def test_levels_are_stage_kinds():
    history = {"structured-planning-notes.md", "structured-implementation-notes.md"}
    guides = [p for d in ("plan-in-phases", "implement-in-phases")
              for p in (ROOT / "skills" / d).glob("*.md") if p.name not in history]
    phrases = ["interfaces phase", "kind of phase", "skeleton-to-cutover"]
    hits = [(p.name, ph) for p in guides for ph in phrases
            if ph in " ".join(p.read_text().lower().split())]
    assert hits == []
    plan_dir = ROOT / "skills" / "plan-in-phases"
    assert (plan_dir / "stage-kinds.md").exists() and not (plan_dir / "phase-kinds.md").exists()
