import hashlib
import itertools
import json
import shutil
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


# A phase.json the phase schema accepts, for reading the fixture plan with read_plan.
PHASE = {"brief": {"role": "r", "why": "w", "how": "h", "before": "b", "after": "a", "assumptions": [],
                   "test_budget": "t", "notes": []}, "record": {}}


def check_fixture_layouts(tmp_path):
    """Each kind of file pd saves round-trips byte-identical in indent 1 and is normalized from indent 2."""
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


def check_fixture_plan(tmp_path):
    """The fixture plan and stage save byte-identical; the indent-2 review keeps its findings, normalized."""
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


def check_real_plans(tmp_path):
    """Every real plan file round-trips; every real plan today's schema accepts reads with read_plan."""
    for path in real_files():
        assert round_trips(path, tmp_path), path
    for plan_dir in sorted(p.parent for p in PLANS.glob("*/plan.json")):
        plan_json = json.loads((plan_dir / "plan.json").read_text())
        if not files.validate(plan_json, json.loads(SCHEMAS[0].read_text())):
            read = plan.read_plan(str(plan_dir))
            assert read.plan == plan_json and read.phases, plan_dir


# Reaches a $ref (outcome sources), pattern (outcome id, finding stage) and minItems (phases, brief files) rule.
DEEP = {"outcomes": [{"id": "X", "sources": [{"doc": 1}]}], "phases": [], "brief": {"files": []},
        "findings": [{"stage": "1", "severity": "huge"}]}


def digest(problems):
    return f"{len(problems)}:" + hashlib.sha256(json.dumps(problems).encode()).hexdigest()[:12]


def check_validate_parity():
    """validate gives the (path, problem) pairs plan-check.py gave against each schema, as their count and digest."""
    captured = [["9:c9273a7fbe9c", "12:4984c4581b8c", "11:01e59fa0d552", "17:4e172027a6db"],
                ["2:a8adf06c5afe", "11:10b8ab933a62", "4:394dc056e973", "13:fc12a62aafa5"],
                ["2:a8adf06c5afe", "16:e54f643b0576", "4:394dc056e973", "18:af997fabe7c4"],
                ["2:b20e7ceb9b89", "5:7edc070177ef", "10:d1a0a9b6f0d4", "13:f5fee1cf309d"]]
    for schema_path, want in zip(SCHEMAS, captured, strict=True):
        schema = json.loads(schema_path.read_text())
        found = [digest(files.validate(data, schema)) for data in (
            {}, {"brief": {"title": 3}, "record": [], "extra": 1}, {"findings": [{"line": -1}], "verdict": 2}, DEEP)]
        assert found == want, schema_path.name


def check_paths(tmp_path):
    """phase_dir and stage_path of the fixture plan; an unknown phase is named."""
    copy = tmp_path / "paths"
    (copy / "01-one").mkdir(parents=True)
    (copy / "plan.json").write_bytes((FIXTURE / "plan.json").read_bytes())
    files.save_json(str(copy / "01-one" / "phase.json"), PHASE)
    read = plan.read_plan(str(copy))
    rows = [(read.phase_dir("01"), str(copy / "01-one")),
            (read.stage_path("01.2"), str(copy / "01-one" / "01.2.json"))]
    for got, want in rows:
        assert got == want
    for call, arg in ((read.phase_dir, "02"), (read.stage_path, "02.1")):
        with pytest.raises(ValueError, match=r"plan\.json.*'02'"):
            call(arg)
    for sid in ("01.10", "01.2"):
        files.save_json(str(copy / "01-one" / f"{sid}.json"), {"sid": sid})
    plan_json, phases = plan.read_plan_files(str(copy))
    assert plan_json == read.plan
    assert [(entry, pj, list(found.items())) for entry, pj, found in phases] == \
        [(read.plan["phases"][0], PHASE, [("01.2", {"sid": "01.2"}), ("01.10", {"sid": "01.10"})])]


def check_errors(tmp_path):
    """A missing, broken or invalid file fails naming the file and, for an invalid one, the field."""
    review = tmp_path / "review.json"
    files.save_json(str(review), FIXTURES["runs/01-data/review.json"])
    assert plan.read_review(str(review)) == FIXTURES["runs/01-data/review.json"]
    bad_review = tmp_path / "review-structure.json"
    files.save_json(str(bad_review), {"findings": [], "verdict": "maybe"})
    with pytest.raises(ValueError, match=r"review-structure\.json.*/verdict"):
        plan.read_review(str(bad_review))
    bad_stage = tmp_path / "01.2.json"
    files.save_json(str(bad_stage), {"brief": {"title": 3}, "record": {}})
    with pytest.raises(ValueError, match=r"01\.2\.json.*/brief"):
        plan.read_stage(str(bad_stage))
    broken = tmp_path / "plan.json"
    broken.write_text('{"format": 3,')
    with pytest.raises(ValueError, match=r"plan\.json"):
        files.load_json(str(broken))
    with pytest.raises(ValueError, match=r"missing\.json"):
        files.load_json(str(tmp_path / "missing.json"))


@pytest.mark.parametrize("line, expected", [('{"a": 1}', {"a": 1}), ("[1]", None), ('"s"', None), ("3", None),
                                             ("not json", None), ("", None)])
def test_json_object(line, expected):
    assert files.json_object(line) == expected


def test_round_trip_and_errors(tmp_path):
    check_fixture_layouts(tmp_path)
    check_fixture_plan(tmp_path)
    check_real_plans(tmp_path)
    check_validate_parity()
    check_paths(tmp_path)
    check_errors(tmp_path)


def test_planned_names(tmp_path):
    copy = tmp_path / "plan"
    shutil.copytree(FIXTURE, copy)
    (copy / "01-one" / "phase.json").write_text("{}")
    assert plan.planned_names(str(copy)) == {"save"}
    doc, stage = json.loads((copy / "plan.json").read_text()), json.loads((copy / "01-one" / "01.1.json").read_text())
    one = {"kind": "function", "name": "one", "shape": "one()", "used_by": ["01.2"]}
    phases = [{**ph, "provides": [{**one, "name": "phased"}]} for ph in doc["phases"]]
    (copy / "plan.json").write_text(json.dumps({**doc, "phases": phases}))
    (copy / "01-one" / "01.1.json").write_text(json.dumps(
        {**stage, "brief": {**stage["brief"], "provides": [one], "uses": ["Plan.stage_path"]}}))
    assert plan.planned_names(str(copy)) == {"save", "phased", "one", "Plan.stage_path"}
    bare = {k: v for k, v in stage["brief"].items() if k not in ("provides", "uses")}
    (copy / "plan.json").write_text(json.dumps({**doc, "existing": []}))
    (copy / "01-one" / "01.1.json").write_text(json.dumps({**stage, "brief": bare}))
    assert plan.planned_names(str(copy)) == set()


def test_call_schema():
    """Each kind's --json-schema object: root definitions, no top-level combinator, every key required."""
    common = {"handoff": [], "process": None}
    work = {**common, "reason": None, "files": [{"path": "a.py", "change": "c"}], "deviations": [],
            "verified": {"ran": [], "read": [], "unverified": []}}
    finding = {"type": "bug", "severity": "blocking", "stage": "01.1", "file": "a.py", "line": 1, "evidence": "e",
               "action": "fix", "fix_paths": ["a.py"], "removes": [], "size": None, "kind": None, "level": None}
    review = {**common, "verdict": "not-ready", "findings": [finding]}
    samples = {"build": {**work, "result": "done", "done_when": [{"item": "i", "met": True, "how": "h"}]},
               "prepare": {**work, "result": "escalate", "level": "spec",
                           "reason": {"needs": "n", "paths": ["b.py"], "why": "w"}},
               "conformance": review}
    samples |= {"fix": samples["build"], "revise": samples["prepare"], "structure": review}
    part = {"asserts": ["assert x"], "decides": "a.py:1", "line": "l", "reader": "r", "change": "c", "failed": "f",
            "also_failed": []}
    samples["test-writer"] = {"process": None, "covered": [{"outcome": "o", "by": "t.py::test_a"}], "skipped": [],
                              "tests": [{"test": "t.py::test_a", "outcomes": ["o"], "entry": "e", "parts": [part]}],
                              "failing": [], "conventions": [{"id": "C1", "rule": "r", "source": "s", "effect": "e",
                                                              "test": "t.py::test_a"}]}
    samples["test-reviewer"] = {"process": None, "tests": [{"test": "t.py::test_a", "verdict": "cut", "failed": [2],
                                                            "cut": ["assert x"], "reason": "r"}]}
    for kind in plan.REPORT_KINDS:
        found = plan.call_schema(kind)
        assert "definitions" in found and not {"anyOf", "oneOf", "allOf"} & found.keys(), kind
        assert set(found["required"]) == samples[kind].keys(), kind
        assert files.validate(samples[kind], found) == [], kind
        assert files.validate({**samples[kind], "extra": 1}, found), kind
        assert files.validate({k: v for k, v in samples[kind].items() if k != "process"}, found), kind
    with pytest.raises(ValueError, match="'reuse'"):
        plan.call_schema("reuse")
