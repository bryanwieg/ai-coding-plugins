"""The layered plan, format 3: plan.json's phase contracts, outline stages and the layer rules, on the rate-limit
plan of test_pd_plan_check."""

import itertools

import pytest
from test_pd_plan_check import (FILES, P1, PHASE, brief, changed, docs, errors, foreign_decision, kinds, phase_md, phased,
                                 run, work)

from pd.data.files import validate
from pd.data.plan import layer_schema

OUTLINE_KEYS = ("revision", "title", "kind", "order", "files", "provides", "uses", "load", "answers", "tests")
LOAD = {"pattern": {"where": "app/views.py:1-2", "shows": "def login"}, "choices": [], "relies_on": [],
        "semantics": [], "after_run": False, "retires": []}


def layered(f):
    """Format 3, phase 01 a work phase listing its contracts and files, O1's test in phase 01."""
    kinds("interfaces", "internals")(f)
    plan = f["plan.json"]
    plan["format"] = 3
    plan["outcomes"][0]["phase"] = "01"
    plan["phases"][0].update(**listing(f, ("01.1", "01.2")))
    for sid in ("01.1", "01.2", "02.1"):
        brief(f, sid)["item_answers"] = []


def listing(f, sids):
    """The provides and files of stages sids, as plan.json lists them for their phase."""
    def items(key):
        return list(itertools.chain.from_iterable(brief(f, sid)[key] for sid in sids))
    files = [{k: x[k] for k in ("path", "action", "lines")} for x in items("files")]
    return {"provides": items("provides"), "files": files}


def outlined(f):
    """01.1 and 01.2 hold outlines only: no goal, only their outcome tests."""
    for sid in ("01.1", "01.2"):
        b = {**brief(f, sid), "load": LOAD, "answers": []}
        b["tests"] = [t for t in b["tests"] if t["kind"] == "outcome"]
        f[f"{P1}{sid}.json"]["brief"] = {k: b[k] for k in OUTLINE_KEYS}


def provider(kind):
    """02.1, internals in another module, uses check_rate, which 01.1 of kind provides."""
    def change(f):
        phased({"01": [], "02": ["01"], "03": ["01", "02"]},
               {"02.1": work("two", "app/two.py", ["check_rate"]), "03.1": docs("03.1")})(f)
        f["plan.json"]["format"] = 3
        brief(f, "01.1")["kind"] = kind
    return change


def test_interfaces_first(tmp_path):
    _, rows, _ = run(tmp_path, changed(provider("internals")))
    assert "interfaces-first" in errors(rows), rows
    _, rows, _ = run(tmp_path, changed(provider("skeleton+interfaces")))
    assert "interfaces-first" not in errors(rows), rows


def test_outline_stages_check_and_render(tmp_path):
    code, rows, summary = run(tmp_path, changed(layered, outlined))
    assert code == 0, rows
    assert P1 + "phase.md" in summary["rendered"]
    assert phase_md(tmp_path).count("Brief: written at prepare") == 2


@pytest.mark.parametrize("cited, flagged", [("D2", True), ("D1", False)])
def test_outline_stage_names_decisions(tmp_path, cited, flagged):
    # a brief written at prepare keeps the outline's files, so another phase's id there fails every brief try;
    # phase.md shows its own decisions' ids, so those may be cited
    def cite(f):
        foreign_decision(f)
        brief(f, "01.1")["files"][0]["role"] += f" ({cited})"
    _, rows, _ = run(tmp_path, changed(layered, outlined, cite))
    assert [(x["where"], x["kind"]) for x in rows if x["kind"] == "standalone"] == \
        [("01.1/files/0/role", "standalone")] * flagged


def test_spec_numbers_wait_for_briefs(tmp_path):
    (tmp_path / "rules.md").write_text("Users must log in.\n\n| Measured | Limit |\n|---|---|\n| Tries | 17 |\n")
    for files, extra in ((changed(layered, outlined), ()), (changed(gated), ("--outline-phase", "02"))):
        _, rows, _ = run(tmp_path, files, "--spec", tmp_path / "rules.md", *extra)
        assert "spec-numbers" not in {x["kind"] for x in rows}, rows


def test_plan_only_check(tmp_path):
    plan = changed(layered)["plan.json"]
    code, rows, summary = run(tmp_path, {"plan.json": plan}, "--plan-only")
    assert code == 0, rows
    assert summary["rendered"] == [] and not (tmp_path / "plan" / P1).exists()
    plan["phases"][0]["files"] = []
    code, rows, _ = run(tmp_path, {"plan.json": plan}, "--plan-only")
    assert code == 1 and errors(rows) == {"schema"}, rows
    # the outline copies plan.json's contracts verbatim, so their shape limit is checked here
    plan = changed(layered)["plan.json"]
    plan["phases"][0]["provides"][0]["shape"] = "x" * 201
    code, rows, _ = run(tmp_path, {"plan.json": plan}, "--plan-only")
    assert code == 1 and errors(rows) == {"shape"} and [x["where"] for x in rows if x["kind"] == "shape"] == ["01"], rows


def gated(f):
    """Phases 01 and 02 outlined, the docs phase 03 not written yet, O1 owned by phase 02."""
    phased({"01": [], "02": ["01"], "03": ["01", "02"]}, {"02.1": work("two", "app/two.py", ["check_rate"])})(f)
    plan = f["plan.json"]
    plan["format"] = 3
    plan["outcomes"][0]["phase"] = "02"
    for ph, sids in ((plan["phases"][0], ("01.1", "01.2")), (plan["phases"][1], ("02.1",))):
        ph.update(**listing(f, sids))
    for sid in ("01.1", "01.2", "02.1"):
        b = {**brief(f, sid), "load": LOAD, "answers": []}
        b["tests"] = [t for t in b["tests"] if t["kind"] == "outcome"]
        f[f"{P1}{sid}.json" if sid < "02" else f"02-p/{sid}.json"]["brief"] = {k: b[k] for k in OUTLINE_KEYS}
    f["models-available.json"] = {"tool": "claude", "subagent_model_choice": "allowed",
                                  "models": [{"id": m, "efforts": ["medium", "high"]} for m in ("haiku", "sonnet")]}


def test_outline_phase_gate(tmp_path):
    code, rows, _ = run(tmp_path, changed(gated), "--outline-phase", "02")
    assert code == 1 and [(x["where"], x["kind"]) for x in rows] == [("O1", "coverage")], rows

    def owned_by_01(f):  # O1's test is 01's; an error in 01's files; 02.1 needs thinking 2, retires with no reason
        f["plan.json"]["outcomes"][0]["phase"] = "01"
        brief(f, "01.1")["order"] = "after 09.9"
        brief(f, "02.1")["load"] = {**LOAD, "retires": ["old_check"], "semantics": ["secrets"]}
    code, rows, summary = run(tmp_path, changed(gated, owned_by_01), "--outline-phase", "02")
    assert code == 1 and errors(rows) == {"candidate-unanswered"} and summary["rendered"] == [], rows
    answers = [{"candidate": "one-fact", "answer": "keep", "reason": "both facts stand"}]
    code, rows, _ = run(tmp_path, changed(gated, owned_by_01, lambda f: brief(f, "02.1").update(answers=answers)),
                        "--outline-phase", "02")
    assert code == 0, rows

    def only_01(f):  # 01 outlined alone; check_rate, which plan.json gives phase 01, is used only by phase 02
        del f["02-p/02.1.json"]
        f["plan.json"]["outcomes"][0]["phase"] = "01"
        brief(f, "01.2")["uses"] = []
    code, rows, _ = run(tmp_path / "only-01", changed(gated, only_01), "--outline-phase", "01")
    assert "internal" not in {x["kind"] for x in rows}, rows


def test_phase_contracts(tmp_path):
    def broken(f):  # 02 lists no files and a contract no stage gives; 01 omits check_rate, which 02.1 uses; O1 in docs
        plan = f["plan.json"]
        del plan["phases"][1]["files"]
        plan["phases"][1]["provides"] = [{**brief(f, "01.1")["provides"][0], "name": "throttle"}]
        plan["phases"][0]["provides"] = []
        plan["outcomes"][0]["phase"] = "03"
    _, rows, _ = run(tmp_path, changed(gated, broken))
    found = sorted((x["where"], x["msg"]) for x in rows if x["kind"] == "phase-contracts")
    assert [w for w, _ in found] == ["02", "02", "02.1", "O1"], rows
    assert "files" in found[0][1] + found[1][1] and "throttle" in found[0][1] + found[1][1]
    assert all(w in found[2][1] for w in ("check_rate", "phase 01", "phase 02")) and "phase 03" in found[3][1]


def test_layer_schemas():
    f = changed(layered, outlined)
    finding = {"type": "bug", "when": "now", "phase": "01", "stage": None, "files": [], "evidence": "e",
                   "recommendation": "r"}
    question = {"question": "q", "options": ["a", "b"], "recommendation": "a", "why": "w"}
    answer = {"stage": "01.2", "candidate": "one-fact", "answer": "keep", "reason": "r"}
    draft = {k: v for k, v in brief(FILES, "01.1").items() if k not in ("files", "item_answers")}
    samples = {"plan": {"plan": {k: v for k, v in f["plan.json"].items() if k != "reader_answers"},
                        "reader_answers": []},
               "brief": {"brief": draft, "item_answers": [], "questions": [question]},
               "outline": {"phase": PHASE["brief"], "stages": [{"id": "01.2", "brief": brief(f, "01.2")}],
                           "answers": [answer]},
               "architecture": {"findings": [finding]}, "outline-review": {"findings": []}}
    for layer, sample in samples.items():
        assert validate(sample, layer_schema(layer)) == [], layer
        assert validate({**sample, "extra": 1}, layer_schema(layer)), layer
        assert not {"anyOf", "oneOf", "allOf"} & set(layer_schema(layer)), layer  # the API refuses them at the top
    for layer, part in (("plan", "reader_answers"), ("outline", "answers"), ("brief", "item_answers")):
        assert part in layer_schema(layer)["properties"] and not layer_schema(layer).get("required"), layer
    stage = {"id": "01.1", "brief": brief(FILES, "01.1")}
    assert validate({"phase": PHASE["brief"], "stages": [stage]}, layer_schema("outline"))
    with pytest.raises(ValueError, match="other"):
        layer_schema("other")
