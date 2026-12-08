"""Scripted pushback and coding as writing difficulty: plan-check on the rate-limit plan of test_pd_plan_check."""

import pytest
from test_layered_plan import OUTLINE_KEYS, listing
from test_pd_plan_check import P1, brief, changed, errors, kinds, phase_md, run

from pd.rules.load import NEEDS
from pd.rules.pushback import candidates, routed

# 01.2's items as plan-check lists them from its draft: its no-pattern, after_run and format facts and two candidates
ANSWERED = (("k1", "kept"), ("k2", "kept"), ("k3", "kept"), ("c1", "keep"), ("c2", "keep"))
OFFERED = [{"id": m, "efforts": ["medium", "high"]} for m in ("haiku", "sonnet", "opus")]


def load(pattern=True, semantics=(), after_run=False):
    return {"pattern": {"where": "app/views.py:1-2", "shows": "def login"} if pattern else None, "choices": [],
            "relies_on": [], "semantics": list(semantics), "after_run": after_run, "retires": []}


def loaded(sid, **facts):
    def change(f):
        brief(f, sid)["load"] = load(**facts)
        brief(f, sid).pop("model_basis", None)
    return change


def layered(fmt, answers=()):
    """Format fmt, phase 01 a work phase meeting the phase contracts; 01.2 crosses with no pattern, after_run and
    format (coding 2, span 4), its items answered by answers, (id, verdict) pairs; the other stages have none."""
    def change(f):
        kinds("interfaces", "internals")(f)
        plan = f["plan.json"]
        plan["format"] = fmt
        plan["outcomes"][0]["phase"] = "01"
        plan["phases"][0].update(**listing(f, ("01.1", "01.2")))
        f["models-available.json"] = {"tool": "claude", "subagent_model_choice": "allowed", "models": OFFERED}
        loaded("01.1")(f)
        loaded("01.2", pattern=False, semantics=["format"], after_run=True)(f)
        for sid in ("01.1", "02.1"):
            brief(f, sid)["item_answers"] = []
        brief(f, "01.2")["item_answers"] = [item_answer(i, v) for i, v in answers]
    return change


def item_answer(id_, verdict):
    return {"id": id_, "verdict": verdict, "reason": "the brief needs it", "command": "", "file": ""}


def unanswered(rows, kind):
    return [x["msg"] for x in rows if x["kind"] == kind and x["level"] == "error"]


def outline_of(answers):
    """01.2 an outline answering keep to the routing candidates in answers."""
    def change(f):
        b = {**brief(f, "01.2"), "answers": [{"candidate": c, "answer": "keep", "reason": "r"} for c in answers]}
        f[f"{P1}01.2.json"]["brief"] = {k: b[k] for k in OUTLINE_KEYS}
    return change


def test_plan_check_pushback(tmp_path):
    _, rows, summary = run(tmp_path, changed(layered(3, ANSWERED)))
    lines = [x["msg"] for x in rows if x["kind"] == "needs" and x["level"] == "info" and x["where"] == "01.2"]
    assert any(m.startswith("01.2: coding 2 from") and "after_run" in m for m in lines), rows
    assert any(m.startswith("01.2: comprehension 1 from span 4") and "format" in m for m in lines), rows
    assert sum(t["stages"] for t in summary["tiers"].values()) == 3 and all("cost" in t for t in
                                                                            summary["tiers"].values())
    assert not {"fact-unanswered", "candidate-unanswered"} & errors(rows) and not item_rows(rows), rows
    _, rows, _ = run(tmp_path, changed(layered(3), outline_of(["band-edge"])))
    assert unanswered(rows, "candidate-unanswered") == [
        "stage 01.2: routing candidate no-pattern-crossing has no answer, or keep without a reason"], rows
    built = lambda f: f[f"{P1}01.2.json"].update(record={"commit": "abc1234"})  # noqa: E731
    _, rows, _ = run(tmp_path, changed(layered(3), built))
    assert not item_rows(rows) and any(x["kind"] == "needs" and x["where"] == "01.2" for x in rows), rows
    _, rows, _ = run(tmp_path, changed(layered(2)))
    assert not {"fact-unanswered", "candidate-unanswered"} & errors(rows) and not item_rows(rows), rows


def item_rows(rows):
    return [(x["where"], x["kind"], x["msg"]) for x in rows if x["kind"].startswith("item")]


def listed(id_, kind, rule):
    return {"id": id_, "kind": kind, "evidence": "e", "rule": rule, "file": ""}


# prepare listed the outline's after_run and format facts and its candidates; the brief then dropped its pattern
LISTED = [listed("k1", "kept", "after_run"), listed("k2", "kept", "format"), listed("c1", "candidate", "band-edge"),
          listed("c2", "candidate", "no-pattern-crossing")]


def test_draft_item_answers(tmp_path):
    with_items = lambda f: f[f"{P1}01.2.json"].update(record={"items": LISTED})  # noqa: E731
    answers = [(i["id"], "kept" if i["kind"] == "kept" else "keep") for i in LISTED]
    # the draft's no-pattern, its own k1, is numbered after the listed kept items
    _, rows, _ = run(tmp_path, changed(layered(3, answers), with_items))
    assert item_rows(rows) == [("01.2", "item-unanswered", "item k3 is not answered; answer it once")], rows
    _, rows, _ = run(tmp_path, changed(layered(3, [*answers, ("k3", "kept")]), with_items))
    assert not item_rows(rows), rows
    code, rows, _ = run(tmp_path, changed(layered(3), lambda f: brief(f, "01.2").pop("item_answers")))
    assert code == 1 and [(w, k) for w, k, m in item_rows(rows) if "item_answers" in m] == [("01.2", "item-answers")]


def test_coding_needs_writing_difficulty(tmp_path):
    def internal(f):
        f["01-rate-limit/01.3.json"] = changed()["01-rate-limit/01.2.json"]
        brief(f, "01.3").update(title="helper", order="after 01.2", provides=[], uses=[], tests=[],
                                files=[{"path": "app/helper.py", "action": "create", "role": "r", "lines": "30-150"}])
        loaded("01.3", pattern=False)(f)
    code, rows, _ = run(tmp_path, changed(loaded("01.1", semantics=["format", "trust_boundary"]),
                                          loaded("01.2", pattern=False, after_run=True), internal))
    assert code == 0, rows
    cells = {x.split("|")[1].strip(): x.split("|")[3].strip() for x in phase_md(tmp_path).splitlines()
             if x.startswith("| 01.")}
    assert cells == {"01.1": "coding:0,comprehension:1,context:0,thinking:0",
                     "01.2": "coding:2,comprehension:0,context:0,thinking:1",
                     "01.3": "coding:0,comprehension:0,context:0,thinking:0"}


# (id, brief fields, dims modules and span, one_fact, the candidates that hold)
EDGES = [
    ("one fact", {}, (0, 0), ["after_run"], ["one-fact"]),
    ("no fact", {}, (0, 0), [], []),
    ("span 2", {}, (0, 2), [], []),
    ("span 3", {}, (0, 3), [], ["band-edge"]),
    ("span 8", {}, (0, 8), [], ["band-edge"]),
    ("span 9", {}, (0, 9), [], []),
    ("unconnected", {"uses": ["a"]}, (2, 0), [], ["unconnected"]),
    ("connected", {"uses": ["a", "b"]}, (2, 0), [], []),
    ("one module", {}, (1, 0), [], []),
    ("no pattern crossing", {"uses": ["a"], "load": load(pattern=False)}, (0, 0), [], ["no-pattern-crossing"]),
    ("no pattern alone", {"load": load(pattern=False)}, (0, 0), [], []),
    ("pattern crossing", {"uses": ["a"]}, (0, 0), [], []),
    ("internals modules", {"kind": "internals", "provides": [{"name": "a"}], "uses": ["b"]}, (2, 0), [],
     ["internals-modules"]),
    ("internals+integration modules", {"kind": "internals+integration", "provides": [{"name": "a"}], "uses": ["b"]},
     (2, 0), [], ["internals-modules"]),
    ("interfaces+internals modules", {"kind": "interfaces+internals", "provides": [{"name": "a"}], "uses": ["b"]},
     (2, 0), [], ["internals-modules"]),
    ("internals one module", {"kind": "internals"}, (1, 0), [], []),
    ("skeleton+interfaces modules", {"kind": "skeleton+interfaces", "provides": [{"name": "a"}], "uses": ["b"]},
     (2, 0), [], []),
]


@pytest.mark.parametrize("fields, dims, one_fact, expected", [r[1:] for r in EDGES], ids=[r[0] for r in EDGES])
def test_candidates(fields, dims, one_fact, expected):
    b = {"kind": "integration", "provides": [], "uses": [], "files": [], "load": load(), **fields}
    assert candidates(b, {"modules": dims[0], "span": dims[1]}, one_fact) == expected


@pytest.mark.parametrize("semantics, one_fact", [(["secrets"], True), (["secrets", "permissions"], False)])
def test_one_fact_shared_flag(semantics, one_fact):
    rows = [{"tier": t, "premium": False, "ratings": dict.fromkeys(NEEDS, 3 * t)} for t in (0, 1)]
    b = {"kind": "integration", "provides": [], "uses": [], "files": [], "checks": ["c"],
         "load": load(semantics=semantics)}
    dims = {"reasoning": 0, "span": 0, "modules": 0, "context_lines": 0, "thinking": 1}
    assert ("one-fact" in routed(rows, b, dims, 1)["held"]) == one_fact
