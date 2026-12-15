"""O6, O8: the review, fix and finish actions over a scripted model call, a fake gate and a temporary git repository."""

import datetime
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from pd.effects.fakes import FakeClock
from pd.effects.system import Runner
from pd.render.inputs import failed_patch_line
from pd.rules.driver import Action
from pd.services import calls, review_fix
from pd.services.run_context import context, read_stages

START = datetime.datetime(2026, 12, 4, 10, 0, tzinfo=datetime.UTC).timestamp()
NO_MEASURE = {"findings": [], "not_measured": []}


def git(top, *args):
    return subprocess.run(["git", "-C", str(top), *args], check=True, capture_output=True, text=True).stdout.strip()


def finding(stage, file, line, **more):
    return {"type": "bug", "severity": "blocking", "stage": stage, "file": file, "line": line, "evidence": "e",
            "action": "fix", "fix_paths": [file], "removes": [], **more}


def make_ctx(tmp_path, monkeypatch, script, suite=""):
    """A phase of stages 01.1-01.3 owning a.py, b.py and c.py; the calls follow script, (label, result, edit)."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    top, phase = tmp_path / "repo", tmp_path / "repo" / "plan" / "01-x"
    phase.mkdir(parents=True)
    git(top, "init", "-q")
    git(top, "config", "user.email", "t@example.com")
    git(top, "config", "user.name", "t")
    for n, name in enumerate("abc", 1):
        (top / f"{name}.py").write_text("x = 1\n")
        brief = {"files": [{"path": f"{name}.py"}], "checks": ["true"], "provides": [], "kind": "internals",
                 "order": "first"}
        (phase / f"01.{n}.json").write_text(json.dumps({"brief": brief, "record": {}}))
    (top / "plan" / "plan.json").write_text(json.dumps({"phases": [{"phase": "01", "dir": "01-x"}], "existing": []}))
    (phase / "phase.json").write_text(json.dumps({"brief": {}, "record": {"preexisting": [], "start_commit": ""}}))
    git(top, "add", "-A")
    git(top, "commit", "-q", "-m", "start")
    args = SimpleNamespace(phase_dir=str(phase), repo=str(top), table=None, allow_fable=False, work=None,
                           build={"instructions": [], "subject_suffix": "", "trailers": ["T: 1"], "suite": suite})
    ctx = context(args, Runner(), FakeClock(START), None)
    log = SimpleNamespace(calls=[], rejected=[], tried=[], finished=[])
    ctx.gate = SimpleNamespace(
        measurer=SimpleNamespace(plan_existing=lambda d: [], stage_scope=lambda b, e: {"allow": [], "contract_paths": [], "provided": []},
                                 measure=lambda *a: NO_MEASURE, removed_tests=lambda top, base, paths: [],
                                 changed_tests=lambda top, base, paths: []),
        can_try=lambda sid, model, effort: (log.tried.append(model) or model != "m2", ""),
        reject=lambda sid, why: log.rejected.append(sid),
        commit=lambda sid, suffix, trailers: git(top, "commit", "-q", "--allow-empty", "-am", sid) or "abc123",
        finish=lambda stopped, trailers: log.finished.append((stopped, trailers)))
    monkeypatch.setattr(ctx.git, "changed_since", lambda base: [])
    ctx.routing = SimpleNamespace(premium_cap=lambda: 1.0,
                                  route=lambda role, needs, asked: {"model": role, "effort": "high", "premium": False})
    ctx.planning = SimpleNamespace(check_phase=lambda *a: (0, []))
    steps = list(script)

    def call(_ctx, ask, pair):
        label, result, edit, *more = steps.pop(0)
        assert ask["label"] == label
        folder = Path(ctx.work) / f"{len(log.calls) + 1:02d}-{label}"
        folder.mkdir()
        (folder / "inputs.json").write_text(json.dumps({"call": {"label": label, "kind": "fake", "stage": None,
                                                                  "model": pair["model"], "effort": "high",
                                                                  "commit": "c0", "started": "t"}}))
        out = edit(top, phase)
        log.calls.append((ask, pair["model"], folder))
        if ask["what"] == "review":
            return {"exit": 0, "report": out, "edited": False, "stderr": "", "folder": str(folder), "result": result,
                    **(more[0] if more else {})}
        report = {"result": result if label == "revise" else "done", "level": None, "reason": None, "handoff": [label],
                  **(more[0] if more else {})}
        (folder / "report.json").write_text(json.dumps(report))
        return {"exit": 0, "report": report, "edited": False, "stderr": "", "folder": str(folder), "result": result}

    monkeypatch.setattr(review_fix, "call", call)
    monkeypatch.setattr(review_fix, "record_charged",
                        lambda _c, what, pair, res, flags: {"result": res["result"], "measured": [], "outside": []})
    monkeypatch.setattr(review_fix, "call_inputs", lambda _c, sid, kind, extra: {
        "items": [{"name": "line", "source": "fake", "text": t} for t in extra], "handoffs": [], "reference": []})
    monkeypatch.setattr(review_fix, "stage_pair", lambda _c, brief, inputs, steps, found: {
        "model": f"m{min(steps['up'], 3)}", "effort": "high", "premium": False})
    monkeypatch.setattr(review_fix, "dimensions", lambda *a: {})
    monkeypatch.setattr(review_fix, "needs", lambda dims: dims)
    monkeypatch.setattr(review_fix, "is_top", lambda needs: False)
    return ctx, top, phase, log


def reports(*found):
    """A review call's checked report with those findings."""
    return lambda _top, _phase: {"findings": list(found), "verdict": "not-ready", "handoff": [], "process": None}


def edits(text):
    def edit(top, _phase):
        (top / "a.py").write_text(text)
    return edit


def nothing(_top, _phase):
    pass


def measured_finding(kind, level, file, line, edited=True):
    return {"kind": kind, "level": level, "file": file, "line": line, "name": "f", "metric": "lines", "value": 9,
            "limit": 6, "detail": "d", "edited": edited}


def test_review_pair_pins_the_conformance_review(tmp_path, monkeypatch):
    script = [("review", "done", reports()), ("code-reviewer", "done", reports())]
    ctx, _top, _phase, log = make_ctx(tmp_path, monkeypatch, script)
    ctx.settings = {**ctx.settings, "review_pair": "opus medium"}
    asked = []
    ctx.routing.route = lambda role, needs, request: asked.append((role, request.get("pinned"))) or {
        "model": role, "effort": "high", "premium": False}
    monkeypatch.setattr(ctx.gate.measurer, "measure", lambda *a: {"findings": [], "not_measured": []})
    review_fix.carry(ctx, Action("review", None, {"round": 1, "passes": ["conformance", "structure", "reuse"]}))
    # the conformance review takes the pinned row; the structure pass keeps its own pick
    assert asked[0] == ("review", "opus medium") and all(pin is None for _, pin in asked[1:])
    assert [c[0]["label"] for c in log.calls] == ["review", "code-reviewer"]


def test_review_and_fix(tmp_path, monkeypatch):
    dup = {"type": "reuse", "kind": "duplicate", "level": "high"}
    script = [("review", "done", reports(finding("01.1", "a.py", 1), finding("01.3", "c.py", 2, **dup))),
              ("code-reviewer", "done", reports(finding("01.2", "b.py", 5, type="structure", kind="pattern",
                                                        level="medium"))),
              ("fix-01.1", "failed", edits("x = 2\n")), ("fix-01.1", "accepted", edits("x = 3\n")),
              ("fix-01.3", "failed", nothing), ("fix-01.3", "failed", nothing), ("fix-01.3", "accepted", nothing),
              ("revise", "revised", nothing)]
    ctx, top, phase, log = make_ctx(tmp_path, monkeypatch, script)
    # the reuse pass calls no model: its finding is the driver's measured one
    copied = measured_finding("duplicate", "high", "b.py", 5)
    monkeypatch.setattr(ctx.gate.measurer, "measure", lambda *a: {"findings": [copied], "not_measured": []})
    reviewed = review_fix.carry(ctx, Action("review", None, {"round": 1, "passes": ["conformance", "structure",
                                                                                    "reuse"]}))
    found = reviewed["found"]
    assert sorted(found) == [("conformance", 1, 0), ("conformance", 1, 1), ("reuse", 1, 0), ("structure", 1, 0)]
    record = json.loads((phase / "phase.json").read_text())["record"]
    assert [x["status"] for x in record["findings"]] == ["open"] * 4

    done = review_fix.carry(ctx, Action("fix", None, {"round": 1, "found": found}))
    assert done == {"restart": "01.2"}
    assert [(a["label"], model) for a, model, _ in log.calls[2:]] == [
        ("fix-01.1", "m0"), ("fix-01.1", "m1"), ("fix-01.3", "m0"), ("fix-01.3", "m1"), ("fix-01.3", "m3"),
        ("revise", "revise")]
    # the failed try's diff is kept before the tree is restored, and named in the retry
    patch = log.calls[2][2] / "failed.patch"
    assert "+x = 2" in patch.read_text() and failed_patch_line(str(patch)) in log.calls[3][0]["extra"]
    assert (top / "a.py").read_text() == "x = 3\n" and git(top, "log", "-1", "--format=%s") == "01.3"
    assert log.tried == ["m2", "m3"] and log.rejected == []
    # the conflicting findings go to the reviser as one problem; their passes are shelved for the restart
    problem = log.calls[-1][0]["extra"][0]
    assert "practice: stage 01.2" in problem and "open: fix `structure` in 01.2 at b.py:5" in problem
    assert "open: fix `reuse` in 01.2 at b.py:5" in problem
    assert (phase / "review-structure-1.json").exists() and not (phase / "review-reuse.json").exists()
    record = json.loads((phase / "phase.json").read_text())["record"]
    assert record["review_restarts"] == 1
    assert [(x["pass"], x["index"], x["status"]) for x in record["findings"]] == [
        ("conformance", 0, "fixed"), ("conformance", 1, "fixed")]

    # a pass file breaking the practice finding rules halts the review
    (phase / "review-structure-r2.json").write_text(json.dumps({"findings": [
        finding("01.2", "b.py", 5, type="structure", kind="pattern")], "verdict": "not-ready"}))
    with pytest.raises(review_fix.Halt) as halted:
        review_fix.carry(ctx, Action("review", None, {"round": 2, "passes": ["structure"]}))
    assert (halted.value.reason, halted.value.detail) == ("review-invalid",
                                                          "/findings/0: a structure finding needs a level")
    # a measured finding on a file 01.2 and 01.3 list goes to 01.2, built last as it is ordered after 01.3
    for sid, order in (("01.2", "after 01.3"), ("01.3", "first")):
        doc = json.loads((phase / f"{sid}.json").read_text())
        doc["brief"] = {**doc["brief"], "order": order, "files": [{"path": "b.py"}]}
        (phase / f"{sid}.json").write_text(json.dumps(doc))
    measured = {"kind": "duplicate", "level": "high", "file": "b.py", "line": 1, "name": "f", "metric": "lines",
                "value": 9, "limit": 6, "detail": "d", "edited": True}
    monkeypatch.setattr(ctx.gate.measurer, "measure", lambda *a: {"findings": [measured], "not_measured": []})
    assert [f["stage"] for f in review_fix._driver_findings(ctx, "reuse", [])] == ["01.2"]
    # stages are read back in numeric order, not by file name
    numbered = tmp_path / "numbered"
    numbered.mkdir()
    for sid in ("04.10", "04.2", "04.11", "04.1"):
        (numbered / f"{sid}.json").write_text("{}")
    assert list(read_stages(SimpleNamespace(pdir=str(numbered)))) == ["04.1", "04.2", "04.10", "04.11"]


def test_driver_test_note_kept_across_review_and_shelve(tmp_path, monkeypatch):
    ctx, _top, phase, _log = make_ctx(tmp_path, monkeypatch, [])
    note = {**finding("01.1", "tests/t.py", 0), "type": "test", "severity": "should-fix", "action": "note",
            "level": "medium", "by": "driver", "fix_paths": [], "evidence": "the fix removed the test test_b"}
    other = finding("01.2", "b.py", 5)

    def review(name, *found):
        (phase / name).write_text(json.dumps({"findings": list(found), "verdict": "not-ready"}))
        return review_fix.carry(ctx, Action("review", None, {"round": 1, "passes": [name[7:-5] or "conformance"]}))

    def conformance():
        return json.loads((phase / "review.json").read_text())["findings"]

    # the driver's note passes the by check of a conformance file; any other `by` entry still halts
    review("review.json", other, note)
    with pytest.raises(review_fix.Halt) as halted:
        review("review-structure.json", finding("01.2", "b.py", 5, type="structure", kind="pattern", level="low",
                                                by="driver"))
    assert halted.value.detail == "review-structure.json has `by` entries: only the driver writes `by`"
    (phase / "review-structure.json").unlink()
    # a rebuild shelves every pass, twice: the restarted file holds the note once, after its other findings, noted
    for found, index in (([other], 1), ([], 0)):
        review_fix.shelve(ctx, ["conformance", "structure", "reuse"])
        review("review.json", *found)
        assert conformance() == [*found, note]
        entries = json.loads((phase / "phase.json").read_text())["record"]["findings"]
        assert {"index": index, "status": "noted", "pass": "conformance", "round": 1} in entries
    assert (phase / "review-2.json").exists()


def test_cut_short_review_leaves_no_file(tmp_path, monkeypatch):
    def absent(top, phase):
        assert not (phase / "review-structure.json").exists()
        return reports(finding("01.2", "b.py", 5, type="structure", kind="pattern", level="low", size=None))(top, phase)

    capped = {"exit": 8, "report": None}
    script = [("code-reviewer", "capped", nothing, capped), ("code-reviewer", "done", absent),
              ("code-reviewer", "failed", nothing, {"exit": 1, "report": None, "stderr": "boom"})]
    ctx, _top, phase, log = make_ctx(tmp_path, monkeypatch, script)
    ctx.routing.route = lambda role, needs, asked: {"model": role, "effort": "high", "premium": role == "pass"}
    monkeypatch.setattr(ctx.gate.measurer, "measure", lambda *a: {"findings": [], "not_measured": []})
    review_fix.carry(ctx, Action("review", None, {"round": 1, "passes": ["structure"]}))
    # the premium call at its cap reruns on the standard review pick, whose report the driver writes
    assert [model for _a, model, _f in log.calls] == ["pass", "review"]
    [written] = json.loads((phase / "review-structure.json").read_text())["findings"]
    assert "size" not in written and "by" not in written
    (phase / "review-structure.json").unlink()
    with pytest.raises(review_fix.Halt) as halted:
        review_fix.carry(ctx, Action("review", None, {"round": 1, "passes": ["structure"]}))
    assert halted.value.reason == "build-error" and not (phase / "review-structure.json").exists()


def test_finish_steps(tmp_path, monkeypatch):
    ctx, top, phase, log = make_ctx(tmp_path, monkeypatch, [], suite="echo boom; exit 3")
    head = git(top, "rev-parse", "HEAD")
    asked = finding("01.1", "a.py", 1, action="plan-gap")
    (phase / "review.json").write_text(json.dumps({"findings": [asked], "verdict": "not-ready"}))
    entries = [{"index": 0, "status": "open", "pass": "conformance", "round": 1},
               {"index": 0, "status": "open", "pass": "structure", "round": 2}]
    (phase / "phase.json").write_text(json.dumps({"brief": {}, "record": {
        "preexisting": [], "start_commit": "", "findings": entries, "suite": [{"exit": 0, "head": head}]}}))

    assert review_fix.carry(ctx, Action("finish", None, {"step": "suite"})) == {"failed": None}
    git(top, "commit", "-q", "--allow-empty", "-m", "later")
    failed = review_fix.carry(ctx, Action("finish", None, {"step": "suite"}))["failed"]
    assert failed.startswith("Suite: failed, exit 3") and "boom" in failed
    record = json.loads((phase / "phase.json").read_text())["record"]
    assert [(x["exit"], x.get("when")) for x in record["suite"]] == [(0, None), (3, "fixes")]

    settled = review_fix.carry(ctx, Action("finish", None, {"step": "settle", "again": ["structure"]}))
    assert settled == {"asked": ["asked: plan-gap `bug` in 01.1 at a.py:1: e"], "gap": True}
    record = json.loads((phase / "phase.json").read_text())["record"]
    assert [x["status"] for x in record["findings"]] == ["asked", "noted"]

    assert review_fix.carry(ctx, Action("finish", None, {"step": "finish"})) == {}
    assert log.finished == [(False, ["T: 1"])]


def test_plan_gap_dropped(tmp_path, monkeypatch):
    ctx, _top, _phase, _log = make_ctx(tmp_path, monkeypatch, [])
    measured = [{"kind": "limit", "level": "high", "file": "b.py", "line": line, "name": "f", "metric": "statements",
                 "value": 30, "limit": 25, "detail": "d", "edited": True} for line in (1, 5)]
    monkeypatch.setattr(ctx.gate.measurer, "measure", lambda *a: {"findings": measured, "not_measured": []})
    refiled = finding("01.2", "b.py", 5, type="structure", kind="limit", level="high", action="plan-gap")
    assert [(f["file"], f["line"]) for f in review_fix._driver_findings(ctx, "structure", [refiled])] == [("b.py", 1)]


def test_practice_passes_without_model(tmp_path, monkeypatch):
    ruling = finding("01.2", "b.py", 1, type="structure", kind="limit", level="high", action="mismeasured")
    ctx, _top, phase, log = make_ctx(tmp_path, monkeypatch, [
        ("code-reviewer", "done", reports(ruling))])
    measured = [measured_finding("limit", "high", "b.py", 1), measured_finding("candidate", "low", "b.py", 3, False)]
    monkeypatch.setattr(ctx.gate.measurer, "measure", lambda *a: {"findings": measured, "not_measured": []})
    for rnd in (1, 2):
        review_fix.carry(ctx, Action("review", None, {"round": rnd, "passes": ["structure", "reuse"]}))
    # only round 1's structure pass calls a model; the others' files have the driver's findings alone
    assert [a["label"] for a, _model, _folder in log.calls] == ["code-reviewer"]
    for name in ("review-reuse.json", "review-reuse-r2.json"):
        doc = json.loads((phase / name).read_text())
        assert doc["verdict"] == "ready"
        assert [(f["kind"], f["action"], f["by"]) for f in doc["findings"]] == [("candidate", "note", "driver")]
    # round 1's mismeasured ruling drops the measured limit finding in both rounds
    assert json.loads((phase / "review-structure.json").read_text())["findings"] == [ruling]
    assert json.loads((phase / "review-structure-r2.json").read_text())["findings"] == []


def test_fix_outside_from_reason_paths(tmp_path, monkeypatch):
    needs_b = {"needs": "b.py", "paths": ["b.py"], "why": "b.py holds it"}
    script = [("review", "done", reports(finding("01.1", "a.py", 1))),
              ("code-reviewer", "done", reports()),
              ("fix-01.1", "failed", nothing, {"reason": needs_b}),
              ("fix-01.1", "accepted", nothing, {"result": "stopped", "reason": needs_b}),
              ("fix-01.2", "accepted", nothing)]
    ctx, _top, _phase, log = make_ctx(tmp_path, monkeypatch, script)
    found = review_fix.carry(ctx, Action("review", None, {"round": 1, "passes": ["conformance", "structure",
                                                                                 "reuse"]}))["found"]
    review_fix.carry(ctx, Action("fix", None, {"round": 1, "found": found}))
    # a done try's reason paths do not move it: it climbs; a stopped one's move the fix to 01.2, which owns b.py
    assert [(a["label"], model) for a, model, _ in log.calls[2:]] == [
        ("fix-01.1", "m0"), ("fix-01.1", "m1"), ("fix-01.2", "m0")]
    assert log.rejected == ["01.1"]


def test_pre_moved_fix_not_moved_again(tmp_path, monkeypatch):
    needs_c = {"needs": "c.py", "paths": ["c.py"], "why": "c.py holds it"}
    script = [("review", "done", reports(finding("01.1", "a.py", 1, fix_paths=["b.py"]))),
              ("code-reviewer", "done", reports()),
              ("fix-01.2", "accepted", nothing, {"result": "stopped", "reason": needs_c}),
              ("revise", "revised", nothing)]
    ctx, _top, _phase, log = make_ctx(tmp_path, monkeypatch, script)
    found = review_fix.carry(ctx, Action("review", None, {"round": 1, "passes": ["conformance", "structure",
                                                                                 "reuse"]}))["found"]
    review_fix.carry(ctx, Action("fix", None, {"round": 1, "found": found}))
    assert [a["label"] for a, _model, _folder in log.calls[2:]] == ["fix-01.2", "revise"]


def built(phase, sid, model, folder):
    """Stage sid's record given one accepted build at model, effort high, whose session lives in folder, its session
    file in the claude-config folder beside it."""
    session = {"id": f"build-{sid}", "mode": "new", "from": None, "folder": str(folder)}
    folder.mkdir(parents=True)
    (folder.parent / "claude-config" / "projects" / "repo").mkdir(parents=True, exist_ok=True)
    (folder.parent / "claude-config" / "projects" / "repo" / f"build-{sid}.jsonl").write_text("")
    (folder / "session.json").write_text(json.dumps({**session, "steps": 1, "totals": {}}))
    path = phase / f"{sid}.json"
    attempt = {"revision": 1, "n": 1, "fix": False, "model": model, "effort": "high", "result": "accepted",
               "session": session}
    path.write_text(json.dumps({**json.loads(path.read_text()), "record": {"attempts": [attempt]}}))
    return session


def test_fix_fork_from_the_build_on_its_pair(tmp_path, monkeypatch):
    """O5: 01.1's fix takes m0 high, its build's pair, and forks the build's session from the build attempt's
    session.folder, recorded as a fork; 01.3's build took m9, so its fix has no session in its call or attempt."""
    script = [("review", "done", reports(finding("01.1", "a.py", 1), finding("01.3", "c.py", 2))),
              ("code-reviewer", "done", reports()), ("fix-01.1", "accepted", nothing),
              ("fix-01.3", "accepted", nothing)]
    ctx, top, phase, log = make_ctx(tmp_path, monkeypatch, script)
    ctx.models.config = os.path.join(ctx.work, "claude-config")
    build = built(phase, "01.1", "m0", Path(ctx.work) / "00-build-01.1")
    built(phase, "01.3", "m9", Path(ctx.work) / "00-build-01.3")
    git(top, "commit", "-q", "-am", "built")
    scripted, charged = review_fix.call, []

    def call(c, ask, pair):  # the real _session builds the attempt session from the ask and a reported fork id
        res = scripted(c, ask, pair)
        reported = SimpleNamespace(session_id="fork-01.1" if ask.get("session") else None)
        return {**res, "session": calls._session(ask, reported, res["folder"])}

    monkeypatch.setattr(review_fix, "call", call)
    monkeypatch.setattr(review_fix, "record_charged", lambda _c, what, pair, res, flags: charged.append(res) or {
        "result": res["result"], "measured": [], "outside": []})
    found = review_fix.carry(ctx, Action("review", None, {"round": 1, "passes": ["conformance", "structure",
                                                                                "reuse"]}))["found"]
    review_fix.carry(ctx, Action("fix", None, {"round": 1, "found": found}))
    fixes = {a["label"]: a for a, _, _ in log.calls if a["label"].startswith("fix-")}
    assert fixes["fix-01.1"].get("session") == {"mode": "fork", "after": build["folder"]}
    assert fixes["fix-01.3"].get("session") is None
    sessions = {Path(r["folder"]).name.split("-", 1)[1]: r.get("session") for r in charged if "folder" in r}
    assert sessions["fix-01.1"] == {"id": "fork-01.1", "mode": "fork", "from": build["id"],
                                    "folder": str(log.calls[2][2])}
    assert sessions["fix-01.3"] is None


def test_second_fix_forks_the_build_not_the_failed_fix(tmp_path, monkeypatch):
    """01.1's fix fails on its build's pair and is tried again on that pair: both fixes fork the build's folder."""
    script = [("review", "done", reports(finding("01.1", "a.py", 1))), ("code-reviewer", "done", reports()),
              ("fix-01.1", "failed", edits("x = 2\n")), ("fix-01.1", "accepted", edits("x = 3\n"))]
    ctx, top, phase, log = make_ctx(tmp_path, monkeypatch, script)
    monkeypatch.setattr(review_fix, "stage_pair", lambda *a: {"model": "m0", "effort": "high", "premium": False})
    ctx.models.config = os.path.join(ctx.work, "claude-config")
    build = built(phase, "01.1", "m0", Path(ctx.work) / "00-build-01.1")
    git(top, "commit", "-q", "-am", "built")
    found = review_fix.carry(ctx, Action("review", None, {"round": 1, "passes": ["conformance", "structure",
                                                                                "reuse"]}))["found"]
    review_fix.carry(ctx, Action("fix", None, {"round": 1, "found": found}))
    fixes = [(a.get("session"), folder) for a, _, folder in log.calls if a["label"] == "fix-01.1"]
    assert [s for s, _ in fixes] == [{"mode": "fork", "after": build["folder"]}] * 2
    assert fixes[1][0]["after"] != str(fixes[0][1])


def test_fix_after_an_earlier_runs_build_starts_fresh(tmp_path, monkeypatch):
    """A build whose session file is not in this run's config folder (an earlier run's, even in the same work
    folder), a run with no config folder, or a build holding no session, is not forked."""
    ctx, _top, phase, _log = make_ctx(tmp_path, monkeypatch, [])
    pair = {"model": "m0", "effort": "high"}
    ctx.models.config = os.path.join(ctx.work, "claude-config")
    here = built(phase, "01.1", "m0", Path(ctx.work) / "00-build-01.1")
    assert calls.fork_ask(ctx, "01.1", pair) == {"session": {"mode": "fork", "after": here["folder"]}}
    os.remove(os.path.join(ctx.models.config, "projects", "repo", "build-01.1.jsonl"))  # the earlier run's, removed
    assert calls.fork_ask(ctx, "01.1", pair) == {}
    built(phase, "01.1", "m0", tmp_path / "old-work" / "03-build-01.1")
    assert calls.fork_ask(ctx, "01.1", pair) == {}
    ctx.models.config = None
    assert calls.fork_ask(ctx, "01.1", pair) == {}
    doc = json.loads((phase / "01.1.json").read_text())
    del doc["record"]["attempts"][0]["session"]
    (phase / "01.1.json").write_text(json.dumps(doc))
    assert calls.fork_ask(ctx, "01.1", pair) == {}
