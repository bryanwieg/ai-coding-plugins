"""The layered plan, format 3: plan.json's phase contracts, outline stages and the layer rules, on the rate-limit
plan of test_pd_plan_check."""

import itertools

import pytest

from pd.rules.stage_shape import shape_problems

from test_pd_plan_check import (P1, brief, changed, docs, errors, kinds, phase_md, phased,
                                 run, work)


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


def test_interfaces_first_at_the_providers_own_outline_gate(tmp_path):
    """Phase 02 is not outlined yet; plan.json lists its file app/two.py, which uses 01.1's check_rate."""
    def at_gate(kind, used_by):
        f = changed(gated)
        del f["02-p/02.1.json"], f["02-p/phase.json"]
        # 01.2 uses check_rate too; not an internals stage, it does not raise the error within the phase
        brief(f, "01.1")["kind"], brief(f, "01.2")["kind"] = kind, "interfaces"
        for holder in (brief(f, "01.1"), f["plan.json"]["phases"][0]):
            holder["provides"][0]["used_by"] = used_by
        return "interfaces-first" in errors(run(tmp_path, f, "--outline-phase", "01")[1])
    assert at_gate("internals", ["app/two.py"])
    assert not at_gate("interfaces+internals", ["app/two.py"])
    assert not at_gate("internals", ["app/views.py", "user"])  # no file of a later phase uses it


def test_outline_stages_check_and_render(tmp_path):
    code, rows, summary = run(tmp_path, changed(layered, outlined))
    assert code == 0, rows
    assert P1 + "phase.md" in summary["rendered"]
    assert phase_md(tmp_path).count("Brief: written at prepare") == 2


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
    plan["phases"][0]["provides"][0]["shape"] = "x" * 221
    code, rows, _ = run(tmp_path, {"plan.json": plan}, "--plan-only")
    assert code == 1 and errors(rows) == {"shape"} and [x["where"] for x in rows if x["kind"] == "shape"] == ["01"], rows
    # at most a tenth over the limit warns and passes: a writer cannot count characters, and a retry costs more
    plan["phases"][0]["provides"][0]["shape"] = "x" * 220
    code, rows, _ = run(tmp_path, {"plan.json": plan}, "--plan-only")
    assert code == 0 and [(x["kind"], x["level"]) for x in rows] == [("shape-near", "warning")], rows
    # an outline cannot edit `existing`, so a name both existing and provided fails here, before any outline is paid for
    plan = changed(layered)["plan.json"]
    plan["existing"].append({**plan["existing"][0], "name": plan["phases"][0]["provides"][0]["name"]})
    code, rows, _ = run(tmp_path, {"plan.json": plan}, "--plan-only")
    assert code == 1 and errors(rows) == {"existing"}, rows


@pytest.mark.parametrize("owner", ["02", None])
def test_outcome_outside_a_work_phase_is_refused_with_what_to_do_about_it(tmp_path, owner):
    """An outcome owned by the docs phase, or by none, names its fix: a documentation outcome is removed."""
    plan = changed(layered)["plan.json"]
    plan["outcomes"][0].pop("phase") if owner is None else plan["outcomes"][0].update(phase=owner)
    code, rows, _ = run(tmp_path, {"plan.json": plan}, "--plan-only")
    said = [x["msg"] for x in rows if x["kind"] == "phase-contracts" and x["where"] == "O1"]
    assert code == 1 and len(said) == 1, rows
    assert "name the work phase whose stages deliver it, or remove an outcome that only says what the" in said[0]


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
    f["models-available.json"] = {"tool": "claude-code", "subagent_model_choice": "allowed",
                                  "models": [{"id": m, "efforts": ["medium", "high"]} for m in ("haiku", "sonnet")]}


def test_layers_asks_a_scaffold_only_of_internals_stages_that_share_work():
    def inner(path, uses=(), provides=()):
        files = [{"path": path, "action": "edit", "lines": "over 150"}]
        return {"phase": "01", "record": {}, "brief": {"kind": "internals", "files": files, "checks": [],
                                                       "uses": list(uses), "provides": [{"name": n} for n in provides]}}

    def layers(*stages):
        staged = {f"01.{i}": s for i, s in enumerate(stages, 1)}
        plan = {"phases": [{"phase": "01", "dir": "01-one", "kind": "work"}]}
        return [x["kind"] for x in shape_problems(plan, staged, {sid: i for i, sid in enumerate(staged)})
                if x["kind"] == "layers"]
    # two unrelated edits: nothing for a scaffold stage to lay down
    assert layers(inner("a.sh"), inner("b.sh", uses=["existing"])) == []
    assert layers(inner("a.py", provides=["f"]), inner("b.py", uses=["f"])) == ["layers"]
    assert layers(inner("a.py"), inner("a.py")) == ["layers"]


def small(*paths, uses=(), provides=(), lines="under 30"):
    files = [{"path": p, "action": "edit", "lines": lines} for p in paths]
    return {"phase": "01", "record": {}, "brief": {"kind": "internals", "files": files, "checks": [],
                                                   "uses": list(uses), "provides": [{"name": n} for n in provides]}}


@pytest.mark.parametrize("stages, found", [
    # a shared file, a shared module (a file and its test) and a used contract each overlap
    ([small("a.py"), small("a.py")], [("small-stage", "01.1"), ("small-stage", "01.2")]),
    ([small("pd/load.py", "tests/test_load.py"), small("x/other.py")], [("small-combine", "01.1")]),
    ([small("pd/load.py"), small("tests/test_load.py")], [("small-stage", "01.1"), ("small-stage", "01.2")]),
    ([small("a.py", provides=["f"]), small("b.py", uses=["f"])], [("small-stage", "01.1"), ("small-stage", "01.2")]),
    # no overlap: combined while within 3 load-carrying files in fewer than 3 modules
    ([small("a.py"), small("b.py")], [("small-combine", "01.1")]),
    ([small("a.py"), small("b.py"), small("c.py")], [("small-combine", "01.1")]),
    ([small("a.py", "b.py"), small("c.py")], []),
    ([small("a.py", "test_a.py"), small("b.py", "test_b.py")], []),
    ([small("a.py", "b.py"), small("c.py"), small("d.py")], [("small-combine", "01.2")]),
    ([small("a.py"), small("b.py"), small("a.md", "b.md")], [("small-combine", "01.1")]),
    # a stage of 30 to 80 lines is not small
    ([small("a.py", lines="30-150"), small("a.py", lines="30-150")], []),
    ([small("a.py"), small("b.py", lines="30-150")], []),
])
def test_small_stages_merge_or_combine(stages, found):
    staged = {f"01.{i}": s for i, s in enumerate(stages, 1)}
    plan = {"phases": [{"phase": "01", "dir": "01-one", "kind": "work"}]}
    got = shape_problems(plan, staged, {sid: i for i, sid in enumerate(staged)})
    assert [(x["kind"], x["where"]) for x in got if x["kind"].startswith("small")] == found
    # a small stage is not counted by layers
    assert not found or "layers" not in {x["kind"] for x in got}


def test_equal_file_names_in_different_folders_are_different_modules():
    def kinds_of(*stages):
        staged = {f"01.{i}": s for i, s in enumerate(stages, 1)}
        plan = {"phases": [{"phase": "01", "dir": "01-one", "kind": "work"}]}
        got = shape_problems(plan, staged, {sid: i for i, sid in enumerate(staged)})
        return [(x["kind"], x["where"], x["msg"]) for x in got if x["kind"].startswith("small")]
    assert not [k for k in kinds_of(small("pkg_a/__init__.py"), small("pkg_b/__init__.py")) if k[0] == "small-stage"]
    combined = kinds_of(small("a/utils.py"), small("b/utils.py"), small("c/utils.py"))
    assert not [k for k in combined if k[0] == "small-combine" and "01.3" in k[2]]
    assert [k[:2] for k in kinds_of(small("pd/load.py"), small("tests/test_load.py"))] == [("small-stage", "01.1"),
                                                                                          ("small-stage", "01.2")]
