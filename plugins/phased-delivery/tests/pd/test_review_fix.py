import datetime
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from pd.effects.fakes import FakeClock
from pd.effects.system import Runner
from pd.rules.driver import Action
from pd.services import calls, review_fix
from pd.services.run_context import context

START = datetime.datetime(2026, 12, 4, 10, 0, tzinfo=datetime.UTC).timestamp()
NO_MEASURE = {"findings": [], "not_measured": []}


def git(top, *args):
    return subprocess.run(["git", "-C", str(top), *args], check=True, capture_output=True, text=True).stdout.strip()


def finding(stage, file, line, **more):
    return {"type": "bug", "severity": "blocking", "stage": stage, "file": file, "line": line, "evidence": "e",
            "action": "fix", "fix_paths": [file], "removes": [], **more}


def make_ctx(tmp_path, monkeypatch, script):
    """The calls follow script, each (label, result, edit) and, optionally, a dict of further result fields."""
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
    git(top, "add", "-A")
    git(top, "commit", "-q", "-m", "start")
    record = {"preexisting": [], "start_commit": git(top, "rev-parse", "HEAD")}
    (phase / "phase.json").write_text(json.dumps({"brief": {}, "record": record}))
    git(top, "add", "-A")
    git(top, "commit", "-q", "-m", "phase")
    args = SimpleNamespace(phase_dir=str(phase), repo=str(top), table=None, allow_fable=False, work=None,
                           build={"instructions": [], "subject_suffix": "", "trailers": ["T: 1"], "suite": ""})
    ctx = context(args, Runner(), FakeClock(START), None)
    log = SimpleNamespace(calls=[], rejected=[], tried=[], finished=[])
    ctx.gate = SimpleNamespace(
        measurer=SimpleNamespace(plan_existing=lambda d: [], stage_scope=lambda b, e: {"allow": [], "contract_paths": [], "provided": []},
                                 measure=lambda *a: NO_MEASURE, change_settings=lambda *a: {}, removed_tests=lambda top, base, paths: [],
                                 changed_tests=lambda top, base, paths: []),
        can_try=lambda sid, model, effort: (log.tried.append(model) or model != "m2", ""),
        reject=lambda sid, why: log.rejected.append(sid),
        commit=lambda sid, suffix, trailers, reason: git(top, "commit", "-q", "--allow-empty", "-am", sid) or "abc123",
        finish=lambda stopped, trailers: log.finished.append((stopped, trailers)))
    monkeypatch.setattr(ctx.git, "changed_since", lambda base: [])
    ctx.routing = SimpleNamespace(route=lambda role, needs, asked, tool: {
        "tool": tool, "model": role, "effort": "high", "premium": False})
    monkeypatch.setattr(calls, "choose_tool", lambda _ctx, role, pin, held, work: ("claude-code", {
        "tool": "claude-code", "figures": {"claude-code": None, "codex": None},
        "override": False, "kept": False, "unavailable": None}))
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
            return {"exit": 0, "process_exit": 0, "report": out, "edited": False, "protected": [], "stderr": "", "folder": str(folder), "result": result, "pair": pair,
                    **(more[0] if more else {})}
        report = {"result": result if label == "revise" else "done", "level": None, "reason": None, "handoff": [label],
                  **(more[0] if more else {})}
        (folder / "report.json").write_text(json.dumps(report))
        return {"exit": 0, "process_exit": 0, "report": report, "edited": False, "protected": [], "stderr": "", "folder": str(folder), "result": result, "pair": pair}

    monkeypatch.setattr(review_fix, "call", call)
    monkeypatch.setattr(review_fix, "record_charged",
                        lambda _c, what, pair, res, flags: {"result": res["result"], "measured": [], "outside": []})
    monkeypatch.setattr(review_fix, "call_inputs", lambda _c, sid, kind, extra: {
        "items": [{"name": "line", "source": "fake", "text": t} for t in extra], "handoffs": [], "reference": []})
    monkeypatch.setattr(review_fix, "stage_pair", lambda _c, sid, brief, inputs, steps, found: {
        "tool": "claude-code", "model": f"m{min(steps['up'], 3)}", "effort": "high", "premium": False})
    monkeypatch.setattr(review_fix, "prepare_needs", lambda _c: {})
    return ctx, top, phase, log


def reports(*found):
    return lambda _top, _phase: {"findings": list(found), "verdict": "not-ready", "stage_answers": [], "handoff": [],
                                 "process": None}


def nothing(_top, _phase):
    pass


def test_driver_test_note_kept_across_review_and_shelve(tmp_path, monkeypatch):
    ctx, _top, phase, _log = make_ctx(tmp_path, monkeypatch, [])
    note = {**finding("01.1", "tests/t.py", 0), "type": "test", "severity": "should-fix", "action": "note",
            "level": "medium", "by": "driver", "fix_paths": [], "evidence": "the fix removed the test test_b"}
    other = finding("01.2", "b.py", 5)

    def review(*found):
        (phase / "review.json").write_text(json.dumps({"findings": list(found), "verdict": "not-ready"}))
        return review_fix.carry(ctx, Action("review", None, {}))

    def conformance():
        return json.loads((phase / "review.json").read_text())["findings"]

    with pytest.raises(review_fix.Halt) as halted:
        review(finding("01.2", "b.py", 5, type="structure", kind="pattern", level="low", by="driver"))
    assert halted.value.reason == "review-invalid"
    review(other, note)
    # a rebuild shelves every pass; a second one must not double the note
    for found, index in (([other], 1), ([], 0)):
        review_fix.shelve(ctx, ["conformance", "tests"])
        review(*found)
        assert conformance() == [*found, note]
        entries = json.loads((phase / "phase.json").read_text())["record"]["findings"]
        assert {"index": index, "status": "noted", "pass": "conformance", "round": 1} in entries
    assert (phase / "review-2.json").exists()


def test_plan_gap_dropped(tmp_path, monkeypatch):
    ctx, _top, _phase, _log = make_ctx(tmp_path, monkeypatch, [])
    measured = [{"kind": "limit", "level": "high", "file": "b.py", "line": line, "name": "f", "metric": "statements",
                 "value": 30, "limit": 25, "detail": "d", "edited": True} for line in (1, 5)]
    monkeypatch.setattr(ctx.gate.measurer, "measure", lambda *a: {"findings": measured, "not_measured": []})
    refiled = finding("01.2", "b.py", 5, type="structure", kind="limit", level="high", action="plan-gap")
    assert [(f["file"], f["line"]) for f in review_fix._driver_findings(ctx, [refiled])] == [("b.py", 1)]


def test_fix_outside_from_reason_paths(tmp_path, monkeypatch):
    needs = {"needs": "b.py, c.py", "paths": ["b.py", "c.py"], "why": "they hold it"}
    split = [finding("01.1", f"{n}.py", 1, fix_paths=[]) for n in "bc"]
    script = [("review", "done", reports(*split)),
              ("fix-01.1", "failed", nothing, {"reason": needs}),
              ("fix-01.1", "accepted", nothing, {"result": "stopped", "reason": needs}),
              ("fix-01.2", "accepted", nothing),
              ("fix-01.3", "accepted", nothing)]
    ctx, _top, phase, log = make_ctx(tmp_path, monkeypatch, script)
    found = review_fix.carry(ctx, Action("review", None, {}))["found"]
    review_fix.carry(ctx, Action("fix", None, {"found": found}))
    # a done try's reason paths do not move it: it is tried again; a stopped one's move each finding to its owner
    assert [(a["label"], model) for a, model, _ in log.calls[1:]] == [
        ("fix-01.1", "m0"), ("fix-01.1", "m0"), ("fix-01.2", "m0"), ("fix-01.3", "m0")]
    told = ["".join(a["extra"]) for a, _m, _f in log.calls[3:]]
    assert [("b.py:1" in text, "c.py:1" in text) for text in told] == [(True, False), (False, True)]
    entries = json.loads((phase / "phase.json").read_text())["record"]["findings"]
    assert [x["status"] for x in entries] == ["fixed", "fixed"]
    assert log.rejected == ["01.1"]


def test_fix_takes_three_tries_on_its_pick_before_one_step_up(tmp_path, monkeypatch):
    script = [("review", "done", reports(finding("01.1", "a.py", 1))),
              *[("fix-01.1", "failed", nothing)] * 3, ("fix-01.1", "accepted", nothing)]
    ctx, _top, _phase, log = make_ctx(tmp_path, monkeypatch, script)
    found = review_fix.carry(ctx, Action("review", None, {}))["found"]
    review_fix.carry(ctx, Action("fix", None, {"found": found}))
    assert [model for _a, model, _ in log.calls[1:]] == ["m0", "m0", "m0", "m1"]


def test_pre_moved_fix_not_moved_again(tmp_path, monkeypatch):
    needs_c = {"needs": "c.py", "paths": ["c.py"], "why": "c.py holds it"}
    script = [("review", "done", reports(finding("01.1", "a.py", 1, fix_paths=["b.py"]))),
              ("fix-01.2", "accepted", nothing, {"result": "stopped", "reason": needs_c}),
              ("revise", "revised", nothing)]
    ctx, _top, _phase, log = make_ctx(tmp_path, monkeypatch, script)
    found = review_fix.carry(ctx, Action("review", None, {}))["found"]
    review_fix.carry(ctx, Action("fix", None, {"found": found}))
    assert [a["label"] for a, _model, _folder in log.calls[1:]] == ["fix-01.2", "revise"]


def built(phase, sid, model, folder, tool="claude-code"):
    session = {"id": f"build-{sid}", "mode": "new", "from": None, "folder": str(folder)}
    folder.mkdir(parents=True)
    (folder.parent / "claude-config" / "projects" / "repo").mkdir(parents=True, exist_ok=True)
    (folder.parent / "claude-config" / "projects" / "repo" / f"build-{sid}.jsonl").write_text("")
    (folder / "session.json").write_text(json.dumps({**session, "steps": 1, "totals": {}}))
    path = phase / f"{sid}.json"
    attempt = {"revision": 1, "n": 1, "fix": False, "tool": tool, "model": model, "effort": "high", "result": "accepted",
               "session": session}
    path.write_text(json.dumps({**json.loads(path.read_text()), "record": {"attempts": [attempt]}}))
    return session


def test_fix_after_an_earlier_runs_build_starts_fresh(tmp_path, monkeypatch):
    ctx, _top, phase, _log = make_ctx(tmp_path, monkeypatch, [])
    pair = {"tool": "claude-code", "model": "m0", "effort": "high"}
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
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    codex = {**pair, "tool": "codex"}
    thread = built(phase, "01.1", "m0", Path(ctx.work) / "01-build-01.1", "codex")
    assert calls.fork_ask(ctx, "01.1", codex) == {}  # no session log yet
    logs = tmp_path / "codex" / "sessions" / "2026" / "12" / "03"
    logs.mkdir(parents=True)
    (logs / "rollout-2026-12-03T10-00-00-build-01.1.jsonl").write_text("")
    assert calls.fork_ask(ctx, "01.1", codex) == {"session": {"mode": "fork", "after": thread["folder"]}}
    assert calls.fork_ask(ctx, "01.1", pair) == {}  # a Claude fix does not fork a Codex build


@pytest.mark.parametrize("named, confirmed, halts", [
    ("D3", True, False), ("D3", False, True), ("D9", True, True), ("D4", True, True), (None, True, True)])
def test_stopped_fix_naming_a_phase_decision_is_noted_only_when_the_reviser_confirms(
        tmp_path, monkeypatch, named, confirmed, halts):
    stopped = {"result": "stopped", "reason": {"needs": "n", "paths": [], "why": "D3 excludes the split",
                                               "decision": named}}
    script = [("review", "done", reports(finding("01.1", "a.py", 1))),
              ("fix-01.1", "accepted", nothing, stopped),
              ("revise", "unchanged", nothing, {"decision_confirmed": confirmed})]
    ctx, _top, phase, log = make_ctx(tmp_path, monkeypatch, script)
    decisions = [{"id": "D3", "text": "t", "phases": ["01"]}, {"id": "D4", "text": "t", "phases": ["02"]}]
    monkeypatch.setattr(review_fix, "read_plan", lambda _dir: SimpleNamespace(plan={"decisions": decisions}))
    found = review_fix.carry(ctx, Action("review", None, {}))["found"]
    if halts:
        with pytest.raises(review_fix.Halt) as halted:
            review_fix.carry(ctx, Action("fix", None, {"found": found}))
        assert halted.value.reason == "practice-unresolved"
    else:
        review_fix.carry(ctx, Action("fix", None, {"found": found}))
        entries = json.loads((phase / "phase.json").read_text())["record"]["findings"]
        assert [e["status"] for e in entries] == ["noted"]
    waived = [f.get("waived") for f in json.loads((phase / "review.json").read_text())["findings"]]
    assert waived == [None if halts else {"decision": "D3", "why": "D3 excludes the split"}]
    problem = log.calls[-1][0]["extra"][0]
    assert f"  - decision named: {'D3' if named == 'D3' else 'none'}" in problem.splitlines()


def test_review_rechecks_only_surviving_tests_after_curation(tmp_path, monkeypatch):
    ctx, _, phase, log = make_ctx(tmp_path, monkeypatch, [("review", "accepted", reports())])
    doc = json.loads((phase / "phase.json").read_text())
    removed, kept = "tests/a.py::test_old", "tests/a.py::test_keep"
    doc["record"]["tests"] = {"writer": {"folder": "writer", "commit": None}}
    doc["record"]["speed_ups"] = [{"result": "accepted", "removed": [removed]}]
    (phase / "phase.json").write_text(json.dumps(doc))
    writer = phase.parent / "writer"
    writer.mkdir()
    (writer / "report.json").write_text(json.dumps({"tests": [{"test": removed + "[1]"}, {"test": kept}]}))
    ctx.settings["test_command"] = "sh -c 'echo $@ && exit 1' tests"
    stale = finding("01.1", "a.py", 1, type="test", evidence=removed)
    (phase / "review-tests.json").write_text(json.dumps({"findings": [stale], "verdict": "not-ready"}))
    result = review_fix.carry(ctx, Action("review", None, {}))
    evidence = str(log.calls[0][0]["extra"])
    assert removed not in evidence and kept in evidence
    assert removed not in str(result["found"]) and kept in str(result["found"])
    # the review had no finding; a rerun takes it as it stands and measures nothing anew
    late = {"kind": "limit", "level": "high", "file": "b.py", "line": 1, "name": "f", "metric": "statements",
            "value": 30, "limit": 25, "detail": "d", "edited": True}
    monkeypatch.setattr(ctx.gate.measurer, "measure", lambda *a: {"findings": [late], "not_measured": []})
    assert review_fix.carry(ctx, Action("review", None, {})) == result
