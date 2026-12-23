"""The review and fix actions over a scripted model call, a fake gate and a temporary git repository."""

import datetime
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from pd.effects.baseline import BaselineError
from pd.effects.fakes import FakeClock
from pd.effects.system import Runner
from pd.rules.driver import Action
from pd.services import calls, review_fix
from pd.services.run_context import context, guarded

START = datetime.datetime(2026, 12, 4, 10, 0, tzinfo=datetime.UTC).timestamp()
NO_MEASURE = {"findings": [], "not_measured": []}


def git(top, *args):
    return subprocess.run(["git", "-C", str(top), *args], check=True, capture_output=True, text=True).stdout.strip()


def finding(stage, file, line, **more):
    return {"type": "bug", "severity": "blocking", "stage": stage, "file": file, "line": line, "evidence": "e",
            "action": "fix", "fix_paths": [file], "removes": [], **more}


def make_ctx(tmp_path, monkeypatch, script):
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
                           build={"instructions": [], "subject_suffix": "", "trailers": ["T: 1"], "suite": ""})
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
            return {"exit": 0, "report": out, "edited": False, "protected": [], "stderr": "", "folder": str(folder), "result": result, "pair": pair,
                    **(more[0] if more else {})}
        report = {"result": result if label == "revise" else "done", "level": None, "reason": None, "handoff": [label],
                  **(more[0] if more else {})}
        (folder / "report.json").write_text(json.dumps(report))
        return {"exit": 0, "report": report, "edited": False, "protected": [], "stderr": "", "folder": str(folder), "result": result, "pair": pair}

    monkeypatch.setattr(review_fix, "call", call)
    monkeypatch.setattr(review_fix, "record_charged",
                        lambda _c, what, pair, res, flags: {"result": res["result"], "measured": [], "outside": []})
    monkeypatch.setattr(review_fix, "call_inputs", lambda _c, sid, kind, extra: {
        "items": [{"name": "line", "source": "fake", "text": t} for t in extra], "handoffs": [], "reference": []})
    monkeypatch.setattr(review_fix, "stage_pair", lambda _c, sid, brief, inputs, steps, found: {
        "tool": "claude-code", "model": f"m{min(steps['up'], 3)}", "effort": "high", "premium": False})
    monkeypatch.setattr(review_fix, "dimensions", lambda *a: {})
    monkeypatch.setattr(review_fix, "needs", lambda dims: dims)
    monkeypatch.setattr(review_fix, "is_top", lambda needs: False)
    return ctx, top, phase, log


def reports(*found):
    """A review call's checked report with those findings."""
    return lambda _top, _phase: {"findings": list(found), "verdict": "not-ready", "handoff": [], "process": None}


def nothing(_top, _phase):
    pass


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
    assert halted.value.reason == "review-invalid"
    (phase / "review-structure.json").unlink()
    # a rebuild shelves every pass, twice: the restarted file holds the note once, after its other findings, noted
    for found, index in (([other], 1), ([], 0)):
        review_fix.shelve(ctx, ["conformance", "structure"])
        review("review.json", *found)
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
    needs_b = {"needs": "b.py", "paths": ["b.py"], "why": "b.py holds it"}
    script = [("review", "done", reports(finding("01.1", "a.py", 1))),
              ("code-reviewer", "done", reports()),
              ("fix-01.1", "failed", nothing, {"reason": needs_b}),
              ("fix-01.1", "accepted", nothing, {"result": "stopped", "reason": needs_b}),
              ("fix-01.2", "accepted", nothing)]
    ctx, _top, _phase, log = make_ctx(tmp_path, monkeypatch, script)
    found = review_fix.carry(ctx, Action("review", None, {"round": 1, "passes": ["conformance", "structure"]}))["found"]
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
    found = review_fix.carry(ctx, Action("review", None, {"round": 1, "passes": ["conformance", "structure"]}))["found"]
    review_fix.carry(ctx, Action("fix", None, {"round": 1, "found": found}))
    assert [a["label"] for a, _model, _folder in log.calls[2:]] == ["fix-01.2", "revise"]


def built(phase, sid, model, folder, tool="claude-code"):
    """Stage sid's record given one accepted build on tool at model, effort high, whose session lives in folder, its
    session file in the claude-config folder beside it."""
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
    """A build whose session file is not in this run's config folder (an earlier run's, even in the same work
    folder), a run with no config folder, or a build holding no session, is not forked; a Codex build is forked
    only on a codex pair while its session log is under $CODEX_HOME/sessions."""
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
              ("code-reviewer", "done", reports()),
              ("fix-01.1", "accepted", nothing, stopped),
              ("revise", "unchanged", nothing, {"decision_confirmed": confirmed})]
    ctx, _top, phase, log = make_ctx(tmp_path, monkeypatch, script)
    decisions = [{"id": "D3", "text": "t", "phases": ["01"]}, {"id": "D4", "text": "t", "phases": ["02"]}]
    monkeypatch.setattr(review_fix, "read_plan", lambda _dir: SimpleNamespace(plan={"decisions": decisions}))
    found = review_fix.carry(ctx, Action("review", None, {"round": 1, "passes": ["conformance", "structure"]}))["found"]
    if halts:
        with pytest.raises(review_fix.Halt) as halted:
            review_fix.carry(ctx, Action("fix", None, {"round": 1, "found": found}))
        assert halted.value.reason == "practice-unresolved"
    else:
        review_fix.carry(ctx, Action("fix", None, {"round": 1, "found": found}))
        entries = json.loads((phase / "phase.json").read_text())["record"]["findings"]
        assert [e["status"] for e in entries] == ["noted"]
    waived = [f.get("waived") for f in json.loads((phase / "review.json").read_text())["findings"]]
    assert waived == [None if halts else {"decision": "D3", "why": "D3 excludes the split"}]
    problem = log.calls[-1][0]["extra"][0]
    assert f"  - decision named: {'D3' if named == 'D3' else 'none'}" in problem.splitlines()


@pytest.mark.parametrize("rnd, label", [(1, "review"), (2, "review-r2")], ids=["round-1", "round-2"])
def test_failed_restore_of_a_fix_halts_in_each_round(tmp_path, monkeypatch, rnd, label):
    def failed_restore():
        raise BaselineError("restore failed", ["a.py"], str(tmp_path / "kept-backup"))

    def fix(top, _phase):
        (top / "a.py").write_text("x = 2\n")
        guarded(failed_restore)

    script = [(label, "done", reports(finding("01.1", "a.py", 1))), ("fix-01.1", "accepted", fix)]
    ctx, top, phase, log = make_ctx(tmp_path, monkeypatch, script)
    found = review_fix.carry(ctx, Action("review", None, {"round": rnd, "passes": ["conformance"]}))["found"]
    with pytest.raises(review_fix.Halt) as halted:
        review_fix.carry(ctx, Action("fix", None, {"round": rnd, "found": found}))
    assert (halted.value.reason, halted.value.final) == ("build-error", True)
    assert (top / "a.py").read_text() == "x = 2\n"
    entries = json.loads((phase / "phase.json").read_text())["record"]["findings"]
    assert [e["status"] for e in entries] == ["open"]
    assert log.rejected == [] and git(top, "log", "--format=%s") == "start"
