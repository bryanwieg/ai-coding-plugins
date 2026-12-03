import importlib.util
import itertools
import json
from pathlib import Path

import pytest

from pd.data import files, plan

PLUGIN = Path(__file__).resolve().parents[2]
PLANS = PLUGIN.parents[1] / ".ai-scratchpad" / "plans"
FIXTURE = Path(__file__).parent / "fixtures" / "plan"
SCHEMAS = [PLUGIN / "skills" / "plan-in-phases" / n for n in ("plan.schema.json", "phase.schema.json",
                                                             "stage.schema.json")]
SCHEMAS.append(PLUGIN / "skills" / "implement-in-phases" / "review.schema.json")
# One of each file pd saves, keys in today's order.
FIXTURES = {
    "plan.json": {"format": 3, "description": "d", "phases": [{"id": "01", "name": "data"}]},
    "build.json": {"limits": {"statements": 25}, "helpers": []},
    "01-data/phase.json": {"brief": {"role": "r"}, "record": {"status": "planned"}},
    "01-data/01.1.json": {"brief": {"title": "t", "order": 1}, "record": {"status": "committed", "tries": []}},
    "runs/01-data/review.json": {"findings": [], "verdict": "ready"},
}


def old_validate():
    spec = importlib.util.spec_from_file_location("plan_check", PLUGIN / "scripts" / "plan-check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.validate


def real_files():
    """Today's plan, build, phase, stage and review files of the repository's plans, when it holds any."""
    patterns = ("*/plan.json", "*/build.json", "*/[0-9][0-9]-*/phase.json", "*/[0-9][0-9]-*/[0-9][0-9].*.json",
                "*/runs/**/review*.json")
    found = itertools.chain.from_iterable(PLANS.glob(pattern) for pattern in patterns)
    return sorted(p for p in found if "plugin-" not in str(p))


def round_trips(path, tmp_path):
    """True when saving what load_json reads from path writes path's data in the indent-1 layout."""
    out = tmp_path / "saved.json"
    files.save_json(str(out), files.load_json(str(path)))
    return out.read_bytes() == (json.dumps(json.loads(path.read_text()), indent=1) + "\n").encode()


def test_round_trip_and_errors(tmp_path):
    for rel, data in FIXTURES.items():
        current = tmp_path / "indent1" / rel
        current.parent.mkdir(parents=True, exist_ok=True)
        current.write_text(json.dumps(data, indent=1) + "\n")
        older = tmp_path / "indent2" / rel
        older.parent.mkdir(parents=True, exist_ok=True)
        older.write_text(json.dumps(data, indent=2))
        before = current.read_bytes()
        files.save_json(str(current), files.load_json(str(current)))
        assert current.read_bytes() == before, rel
        files.save_json(str(older), files.load_json(str(older)))
        assert older.read_bytes() == before, rel
    for path in real_files():
        assert round_trips(path, tmp_path), path
    copy = tmp_path / "fixture-copy"
    copy.mkdir()
    files.save_json(str(copy / "plan.json"), files.load_json(str(FIXTURE / "plan.json")))
    plan.write_stage(str(copy / "01.1.json"), plan.read_stage(str(FIXTURE / "01-one" / "01.1.json")))
    stored = plan.read_review(str(FIXTURE / "01-one" / "review.json"))
    files.save_json(str(copy / "review.json"), stored)
    assert (copy / "plan.json").read_bytes() == (FIXTURE / "plan.json").read_bytes()
    assert (copy / "01.1.json").read_bytes() == (FIXTURE / "01-one" / "01.1.json").read_bytes()
    assert (copy / "review.json").read_text() == json.dumps(stored, indent=1) + "\n"
    assert stored["findings"] == json.loads((FIXTURE / "01-one" / "review.json").read_text())["findings"]

    validate = old_validate()
    for schema_path in SCHEMAS:
        schema = json.loads(schema_path.read_text())
        for data in ({}, {"brief": {"title": 3}, "record": [], "extra": 1}, {"findings": [{"line": -1}], "verdict": 2}):
            assert files.validate(data, schema) == validate(data, schema), (schema_path.name, data)
    for plan_dir in sorted(p.parent for p in PLANS.glob("*/plan.json")):
        plan_json = json.loads((plan_dir / "plan.json").read_text())
        if not validate(plan_json, json.loads(SCHEMAS[0].read_text())):
            read = plan.read_plan(str(plan_dir))
            assert read.plan == plan_json and read.phases, plan_dir

    review = tmp_path / "indent1" / "runs/01-data/review.json"
    assert plan.read_review(str(review)) == FIXTURES["runs/01-data/review.json"]
    bad_review = tmp_path / "review-structure.json"
    bad_review.write_text(json.dumps({"findings": [], "verdict": "maybe"}, indent=1) + "\n")
    with pytest.raises(ValueError, match=r"review-structure\.json.*/verdict"):
        plan.read_review(str(bad_review))
    bad_stage = tmp_path / "01.2.json"
    bad_stage.write_text(json.dumps({"brief": {"title": 3}, "record": {}}, indent=1) + "\n")
    with pytest.raises(ValueError, match=r"01\.2\.json.*/brief"):
        plan.read_stage(str(bad_stage))
    broken = tmp_path / "plan.json"
    broken.write_text('{"format": 3,')
    with pytest.raises(ValueError, match=r"plan\.json"):
        files.load_json(str(broken))
