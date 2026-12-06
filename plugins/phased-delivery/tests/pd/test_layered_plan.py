"""The layered plan, format 3: plan.json's phase contracts, outline stages and the layer rules, on the rate-limit
plan of test_pd_plan_check."""

import pytest
from test_pd_plan_check import P1, brief, changed, docs, errors, kinds, phase_md, phased, run, work

OUTLINE_KEYS = ("revision", "title", "kind", "order", "files", "provides", "uses", "load", "kept", "answers", "tests")
LOAD = {"pattern": {"where": "app/views.py:1-2", "shows": "def login"}, "choices": [], "relies_on": [],
        "semantics": [], "after_run": False, "retires": []}


def layered(f):
    """Format 3, phase 01 a work phase listing its contracts and files, O1's test in phase 01."""
    kinds("interfaces", "internals")(f)
    plan = f["plan.json"]
    plan["format"] = 3
    plan["outcomes"][0]["phase"] = "01"
    plan["phases"][0].update(provides=brief(f, "01.1")["provides"],
                             files=[{"path": x["path"], "action": x["action"], "lines": x["lines"]}
                                    for sid in ("01.1", "01.2") for x in brief(f, sid)["files"]])


def outlined(f):
    """01.1 and 01.2 hold outlines only: no goal, only their outcome tests."""
    for sid in ("01.1", "01.2"):
        b = {**brief(f, sid), "load": LOAD, "kept": [], "answers": []}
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


@pytest.mark.xfail(strict=True, reason="layer_problems is a mock until 02.3")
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


def test_plan_only_check(tmp_path):
    plan = changed(layered)["plan.json"]
    code, rows, summary = run(tmp_path, {"plan.json": plan}, "--plan-only")
    assert code == 0, rows
    assert summary["rendered"] == [] and not (tmp_path / "plan" / P1).exists()
    plan["phases"][0]["files"] = []
    code, rows, _ = run(tmp_path, {"plan.json": plan}, "--plan-only")
    assert code == 1 and errors(rows) == {"schema"}, rows


def gated(f):
    """Phases 01 and 02 outlined, the docs phase 03 not written yet, O1 owned by phase 02."""
    phased({"01": [], "02": ["01"], "03": ["01", "02"]}, {"02.1": work("two", "app/two.py", ["check_rate"])})(f)
    plan = f["plan.json"]
    plan["format"] = 3
    plan["outcomes"][0]["phase"] = "02"
    for ph, sids in ((plan["phases"][0], ("01.1", "01.2")), (plan["phases"][1], ("02.1",))):
        ph.update(provides=[c for sid in sids for c in brief(f, sid)["provides"]],
                  files=[{k: x[k] for k in ("path", "action", "lines")} for sid in sids for x in brief(f, sid)["files"]])
    for sid in ("01.1", "01.2", "02.1"):
        b = {**brief(f, sid), "load": LOAD, "kept": [], "answers": []}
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
    assert code == 1 and errors(rows) == {"fact-unanswered", "candidate-unanswered"} and summary["rendered"] == [], rows
    answers = [{"candidate": "one-fact", "answer": "keep", "reason": "both facts stand"}]
    kept = [{"fact": k, "reason": "the limiter replaces old_check"} for k in ("retires", "secrets")]
    code, rows, _ = run(tmp_path, changed(gated, owned_by_01, lambda f: brief(f, "02.1").update(kept=kept, answers=answers)),
                        "--outline-phase", "02")
    assert code == 0, rows
