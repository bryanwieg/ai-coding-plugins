"""O6, O8: one model call with its reruns, guard, record and patch, over fakes and a temporary git repository."""

import datetime
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from pd.effects.fakes import FakeClock
from pd.effects.models import CallResult
from pd.effects.system import Runner
from pd.render.call_report import report_text
from pd.services import calls
from pd.services.gate import Declined, Refused
from pd.services.run_context import Halt, context, gated

START = datetime.datetime(2026, 12, 3, 10, 0, tzinfo=datetime.UTC).timestamp()
RESETS = START + 3600
PAIR = {"name": "M high", "model": "m", "effort": "high", "cap_usd": 3.0, "premium": True}
REPORT = "built\n\nProcess: the packet was long\nResult: done"


class FakeModels:
    """Each call runs the next scripted step on the call folder; a step returns (exit, report)."""

    def __init__(self, script):
        self.script = list(script)

    def call(self, guide, inputs, reference, pair, folder, limits):
        self.pairs = [*getattr(self, "pairs", []), pair]
        code, report, *structured = self.script.pop(0)(Path(folder))
        (Path(folder) / "stderr.txt").write_text("")
        return CallResult(code, 100, 0.5, 20, 7, "unknown", "unknown", report, *structured)


def git(top, *args):
    subprocess.run(["git", "-C", str(top), *args], check=True, capture_output=True)


def make_ctx(tmp_path, monkeypatch, script):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))  # no status line reading
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    top = tmp_path / "repo"
    phase = top / "plan" / "01-x"
    phase.mkdir(parents=True)
    git(top, "init", "-q")
    git(top, "config", "user.email", "t@example.com")
    git(top, "config", "user.name", "t")
    (top / "a.txt").write_text("a\n")
    (top / "plan" / "plan.json").write_text(json.dumps({"phases": [{"dir": "01-x"}]}))
    (phase / "phase.json").write_text(json.dumps({"brief": {}, "record": {"preexisting": []}}))
    (phase / "01.1.json").write_text(json.dumps({"brief": {"goal": "g"}, "record": {}}))
    git(top, "add", "-A")
    git(top, "commit", "-q", "-m", "start")
    clock = FakeClock(START)
    args = SimpleNamespace(phase_dir=str(phase), repo=str(top), table=None, allow_fable=False, work=None,
                           build={"instructions": [], "subject_suffix": "", "trailers": [], "suite": None})
    ctx = context(args, Runner(), clock, None)
    ctx.models = FakeModels(script)
    recorded = []

    def record(a, on_checks=None):  # as the gate, it logs the try into a record
        doc = json.loads((phase / "phase.json").read_text())
        doc["record"]["runs"] = [*doc["record"].get("runs", []), {"stage": a.stage}]
        (phase / "phase.json").write_text(json.dumps(doc))
        recorded.append(a)
        return {"stage": a.stage, "result": "error", "outside": []}

    ctx.gate = SimpleNamespace(record=record)
    monkeypatch.setattr(calls, "call_inputs", lambda _ctx, sid, kind, extra: {
        "items": [{"name": "line", "source": "fake", "text": t} for t in [f"- Stage: {sid}", *extra]],
        "handoffs": [], "reference": []})
    return ctx, top, phase, recorded


def ask(**changes):
    return {"label": "build-01.1", "kind": "build", "sid": "01.1", "extra": [], "keep_briefs": True,
            "what": "01.1", "flags": {"fix": True}, **changes}


def refused(folder):
    event = {"type": "rate_limit_event", "written_at": "2026-12-03T10:00:00Z", "rate_limit_info": {
        "status": "rejected", "unifiedWindows": {"five_hour": {"utilization": 1, "resetsAt": RESETS}}}}
    (folder / "stream.jsonl").write_text(json.dumps(event) + "\n")
    (folder.parents[4] / "a.txt").write_text("refused\n")
    return 1, ""


def stalled(code=7):
    def step(folder):
        (folder / "stall.md").write_text("Stopped: no progress for 300 s\n")
        top = folder.parents[4]
        (top / "a.txt").write_text("stalled\n")
        (top / "new.txt").write_text("n\n")
        return code, ""
    return step


def done(folder):
    return 0, REPORT, BUILT


def test_call_reruns(tmp_path, monkeypatch):
    ctx, top, _, recorded = make_ctx(tmp_path, monkeypatch, [refused, stalled(), done, stalled(), stalled(),
                                                             stalled(10)])
    res = calls.call(ctx, ask(), PAIR)
    assert ctx.clock.now() > RESETS
    work = Path(ctx.work)
    assert sorted(p.name for p in work.iterdir()) == ["01-build-01.1", "01-build-01.1.rejected-1",
                                                      "01-build-01.1.stalled-1"]
    assert not list(work.glob("*/failed.patch"))
    assert (top / "a.txt").read_text() == "a\n" and not (top / "new.txt").exists()
    assert res["exit"] == 0 and res["folder"] == str(work / "01-build-01.1")
    assert [(a.stage, a.exit_code, a.tokens, a.cost, a.fix) for a in recorded] == [("01.1", 7, None, None, True)]
    week = json.loads((tmp_path / "xdg" / "phased-delivery" / "fable-week.json").read_text())
    assert [(c["stage"], c["cost"]) for c in week["calls"]] == [("01.1", 3.0)]
    with pytest.raises(Halt) as twice:
        calls.call(ctx, ask(label="fix-01.1"), PAIR)
    assert twice.value.reason == "stalled" and "stalled twice: Stopped" in twice.value.detail
    with pytest.raises(Halt) as background:
        calls.call(ctx, ask(label="review"), PAIR)
    assert background.value.reason == "stalled" and "review call stalled: Stopped" in background.value.detail


ANSWERED = {"commit": "abc", "items": [{"id": "i1", "answer": "keep"}]}


def answered_ctx(tmp_path, monkeypatch, changes):
    """make_ctx whose stage 01.1 holds ANSWERED, with one call step changing the record's keys in changes."""
    def step(folder):
        stage = folder.parents[3] / "01-x" / "01.1.json"
        doc = json.loads(stage.read_text())
        stage.write_text(json.dumps({**doc, "record": {**doc["record"], **changes}}))
        return 0, REPORT
    ctx, top, phase, _ = make_ctx(tmp_path, monkeypatch, [step])
    (phase / "01.1.json").write_text(json.dumps({"brief": {"goal": "g"}, "record": ANSWERED}))
    git(top, "commit", "-q", "-am", "answered")
    return ctx, phase


@pytest.mark.xfail(reason="the answer-only record decision comes in stage 01.3", strict=True)
def test_answer_only_record_change_continues(tmp_path, monkeypatch):
    ctx, phase = answered_ctx(tmp_path, monkeypatch, {"items": [{"id": "i1", "answer": "keep, reworded"}]})
    calls.call(ctx, ask(), PAIR)
    assert json.loads((phase / "01.1.json").read_text())["record"] == ANSWERED


def test_other_record_change_halts(tmp_path, monkeypatch):
    ctx, phase = answered_ctx(tmp_path, monkeypatch, {"commit": "def", "items": [{"id": "i1", "answer": "drop"}]})
    with pytest.raises(Halt) as changed:
        calls.call(ctx, ask(), PAIR)
    assert changed.value.reason == "record-changed"
    assert json.loads((phase / "01.1.json").read_text())["record"] == ANSWERED


def test_call_guard(tmp_path, monkeypatch):
    def revise(report):
        def step(folder):
            stage = folder.parents[3] / "01-x"
            (stage / "01.1.json").write_text(json.dumps({"brief": {"goal": "new"}, "record": {}}))
            (stage / "01.2.json").write_text(json.dumps({"brief": {"goal": "added"}, "record": {}}))
            return 0, "", report
        return step

    def recorded_by_call(folder):
        stage = folder.parents[3] / "01-x"
        (stage / "phase.json").write_text(json.dumps({"brief": {}, "record": {"preexisting": [], "built": "x"}}))
        return 0, REPORT

    ctx, _, phase, _ = make_ctx(tmp_path, monkeypatch, [revise(BUILT), revise(REVISED), recorded_by_call])
    built = calls.call(ctx, ask(), PAIR)
    assert built["edited"] and built["report"] == BUILT and built["feedback"] == "the packet was long"
    assert json.loads((phase / "01.1.json").read_text())["brief"] == {"goal": "g"}
    assert not (phase / "01.2.json").exists()
    revised = calls.call(ctx, ask(label="revise", kind="revise", keep_briefs=False, what="revise"), PAIR)
    assert not revised["edited"]
    assert json.loads((phase / "01.1.json").read_text())["brief"] == {"goal": "new"}
    with pytest.raises(Halt) as changed:
        calls.call(ctx, ask(), PAIR)
    assert changed.value.reason == "record-changed"
    assert json.loads((phase / "phase.json").read_text())["record"] == {"preexisting": []}


def test_gated_and_patch(tmp_path, monkeypatch):
    ctx, top, phase, _ = make_ctx(tmp_path, monkeypatch, [])

    def raises(error):
        raise error

    problem = {"file": "01-x/01.1.json", "kind": "revision", "msg": "brief changed"}
    for error, reason, detail in [(Refused([problem], 5), "brief-changed", json.dumps(problem)),
                                  (Refused([problem], 1), "build-error", "start: " + json.dumps(problem)),
                                  (Declined("no accepted attempt"), "build-error", "start: no accepted attempt"),
                                  (RuntimeError("git failed"), "build-error", "start: git failed")]:
        with pytest.raises(Halt) as halt:
            gated("start", raises, error)
        assert (halt.value.reason, halt.value.detail, halt.value.step, halt.value.stage) == (reason, detail, None, None)
    placed = Halt(halt.value.reason, halt.value.detail).at("fix", "01.1")
    assert (placed.reason, placed.step, placed.stage) == ("build-error", "fix", "01.1")
    assert gated("spend", lambda x: x + 1, 1) == 2
    (top / "a.txt").write_text("b\n")
    (top / "new.txt").write_text("n\n")
    (phase / "notes.txt").write_text("plan\n")
    folder = tmp_path / "try"
    folder.mkdir()
    path = calls.keep_patch(ctx, str(folder), ["a.txt", "new.txt", "plan/01-x/notes.txt"])
    patch = Path(path).read_text()
    assert path == str(folder / "failed.patch") and "+b" in patch and "new file mode" in patch and "+n" in patch
    assert "notes" not in patch
    empty = tmp_path / "none"
    empty.mkdir()
    assert calls.keep_patch(ctx, str(empty), ["plan/01-x/notes.txt"]) is None and not list(empty.iterdir())


BUILT = {"result": "done", "reason": None, "files": [{"path": "a.txt", "change": "c"}],
         "done_when": [{"item": "i", "met": True, "how": "h"}], "verified": {"ran": [], "read": [], "unverified": []},
         "deviations": [], "handoff": ["h"], "process": "the packet was long"}
REVISED = {"result": "revised", "level": None, "reason": None, "files": [], "verified": BUILT["verified"],
           "deviations": [], "handoff": [], "process": None}


CALLED = {"label": "build-01.1", "kind": "build", "stage": "01.1", "model": "m", "effort": "high", "commit": "c0",
          "started": "2026-12-03T10:00:00Z"}


def plan_ctx(tmp_path):
    """A ctx of phase 01's run: its plan folder holds plan.json, its phase folder 01-x."""
    plan = tmp_path / "plan"
    plan.mkdir(exist_ok=True)
    (plan / "plan.json").write_text(json.dumps({"phases": [{"phase": "01", "dir": "01-x"}]}))
    return SimpleNamespace(plan_dir=str(plan), pdir=str(plan / "01-x"))


def reported(code, structured):
    return lambda folder: (code, "", structured)


def test_call_structured_report(tmp_path, monkeypatch):
    ctx, _, _, _ = make_ctx(tmp_path, monkeypatch, [reported(0, BUILT), done])
    monkeypatch.setattr(calls, "SCHEMA_KINDS", frozenset({"build"}))
    monkeypatch.setattr(calls, "report_text", lambda kind, report: f"{kind}: {report['result']}\n")
    res = calls.call(ctx, ask(), PAIR)
    folder = Path(res["folder"])
    assert ctx.models.pairs[0] == {**PAIR, "json_schema": calls.call_schema("build")}
    assert json.loads((folder / "report.json").read_text()) == BUILT
    assert (folder / "report.md").read_text() == "build: done\n"
    assert (res["exit"], res["report"], res["feedback"]) == (0, BUILT, "the packet was long") and "line" not in res
    review = calls.call(ctx, ask(label="review", kind="conformance"), PAIR)
    assert "json_schema" not in ctx.models.pairs[1] and review["report"] is None
    assert "line" not in review and "feedback" not in review  # its reply holds a Process line, never read
    assert not (Path(review["folder"]) / "report.json").exists()


def test_call_session_passed_and_returned(tmp_path, monkeypatch):
    """A new or fork session reaches Models.call on a copy of the pair, a stall's rerun asks it again, and the
    result holds the attempt session; with no session the pair has none and the result's session is None."""
    ctx, _, _, _ = make_ctx(tmp_path, monkeypatch, [lambda f: (0, REPORT, BUILT, 0, "new-1"), stalled(),
                                                    lambda f: (0, REPORT, BUILT, 0, "fork-1"), done])
    parent = tmp_path / "build"
    parent.mkdir()
    (parent / "session.json").write_text(json.dumps({"id": "new-1"}))
    pair, fork = dict(PAIR), {"mode": "fork", "after": str(parent)}
    new = calls.call(ctx, ask(session={"mode": "new"}), pair)
    forked = calls.call(ctx, ask(session=fork), pair)
    plain = calls.call(ctx, ask(), pair)
    assert pair == PAIR and [p.get("session") for p in ctx.models.pairs] == [{"mode": "new"}, fork, fork, None]
    assert new["session"] == {"id": "new-1", "mode": "new", "from": None, "folder": new["folder"]}
    assert forked["session"] == {"id": "fork-1", "mode": "fork", "from": "new-1", "folder": forked["folder"]}
    assert Path(forked["folder"] + ".stalled-1").is_dir() and plain["session"] is None


def test_call_missing_or_rejected_report(tmp_path, monkeypatch):
    ctx, _, _, _ = make_ctx(tmp_path, monkeypatch, [reported(0, None), reported(0, {**BUILT, "extra": 1}),
                                                     reported(8, BUILT)])
    monkeypatch.setattr(calls, "SCHEMA_KINDS", frozenset({"build"}))
    results = [calls.call(ctx, ask(), PAIR) for _ in range(3)]
    assert [(r["exit"], r["report"]) for r in results] == [(1, None), (1, None), (8, None)]
    assert results[0]["stderr"] == "the build-01.1 call exited 0 without its structured report (report.json)"
    assert results[1]["stderr"] == "the build-01.1 call's report.json fails its schema: : unknown field 'extra'"
    assert results[2]["stderr"] == "" and all("line" not in r for r in results)
    assert not list(Path(ctx.work).glob("*/report.json"))


def test_report_text():
    built = report_text("build", {**BUILT, "verified": {"ran": ["pytest"], "read": ["x.py"], "unverified": ["gui"]},
                                  "deviations": ["none really"]})
    for part in ("done", "`a.txt`: c", "met: i (h)", "pytest", "x.py", "gui", "none really", "- h", "the packet was long"):
        assert part in built
    stopped = report_text("fix", {**BUILT, "result": "stopped", "process": None,
                                  "reason": {"needs": "a ruling", "paths": ["b.py", "c.py"], "why": "outside the stage"}})
    assert all(part in stopped for part in ("stopped", "a ruling", "b.py, c.py", "outside the stage")) and "Process" not in stopped
    unreasoned = report_text("build", {**BUILT, "result": "stopped"})
    assert "Reason" not in unreasoned
    revise = {"result": "escalate", "level": "spec", "reason": {"needs": "n", "paths": [], "why": "the spec is wrong"},
              "files": [{"path": "plan/b.json", "change": "c"}], "verified": BUILT["verified"], "deviations": [],
              "handoff": [], "process": None}
    text = report_text("revise", revise)
    assert all(part in text for part in ("escalate (spec)", "the spec is wrong", "plan/b.json")) and "Done when" not in text
    finding = {"type": "bug", "severity": "high", "stage": "01.1", "file": "a.py", "line": 3, "evidence": "it breaks",
               "action": "fix it", "size": None, "kind": None, "level": None}
    review = report_text("conformance", {"verdict": "not-ready", "findings": [finding], "handoff": ["h2"], "process": "p"})
    assert all(part in review for part in ("not-ready", "high bug in 01.1 at a.py:3: fix it", "it breaks", "- h2", "p"))


def test_handoff_and_why_from_report(tmp_path, monkeypatch):
    lines = [f"line {n}" for n in range(60)]
    kept = plan_ctx(tmp_path)
    for name, report in [("03-build-01.1", {**BUILT, "handoff": lines}), ("04-fix-01.1", {**BUILT, "handoff": []}),
                         ("05-review", None)]:
        (tmp_path / name).mkdir()
        (tmp_path / name / "inputs.json").write_text(json.dumps({"call": CALLED}))
        if report:
            (tmp_path / name / "report.json").write_text(json.dumps(report))
        calls.keep_handoff(kept, {"folder": str(tmp_path / name)})
    assert json.loads((tmp_path / "03-build-01.1" / "handoff.json").read_text())["lines"] == lines
    assert not list(tmp_path.glob("*/handoff.md"))
    assert not (tmp_path / "04-fix-01.1" / "handoff.json").exists() and not (tmp_path / "05-review" / "handoff.json").exists()
    (tmp_path / "05-review" / "report.md").write_text("Reviewed.\n\n**Handoff**\n- look at b\n\nVerdict: ready\n")
    calls.keep_handoff(kept, {"folder": str(tmp_path / "05-review")})  # report.md's section is never read
    assert not (tmp_path / "05-review" / "handoff.json").exists()
    escalated = {**REVISED, "result": "escalate", "level": "spec",
                 "reason": {"needs": "n", "paths": [], "why": "the spec is wrong"}}
    unchanged = {**REVISED, "result": "unchanged"}
    ctx, _, _, recorded = make_ctx(tmp_path, monkeypatch, [reported(0, escalated), reported(0, unchanged)])
    for kind in ("revise", "prepare"):
        res = calls.call(ctx, ask(label=kind, kind=kind, keep_briefs=False, what=kind), PAIR)
        calls.record_charged(ctx, kind, PAIR, res, {})
    assert [a.why for a in recorded] == ["the spec is wrong", "unchanged"]


def test_call_writes_inputs_json(tmp_path, monkeypatch):
    ctx, top, _, _ = make_ctx(tmp_path, monkeypatch, [refused, done])
    res = calls.call(ctx, ask(), PAIR)
    head = subprocess.run(["git", "-C", str(top), "rev-parse", "HEAD"], check=True, capture_output=True,
                          text=True).stdout.strip()
    record = calls.call_inputs(ctx, "01.1", "build", [])
    final, rejected = Path(res["folder"]), Path(res["folder"] + ".rejected-1")
    starts = [json.loads((f / "inputs.json").read_text())["call"]["started"] for f in (rejected, final)]
    assert starts == ["2026-12-03T10:00:00Z", res["started"]] and starts[0] != starts[1]
    for folder, started in zip((rejected, final), starts):
        written = json.loads((folder / "inputs.json").read_text())
        assert written["call"] == {"label": "build-01.1", "kind": "build", "stage": "01.1", "model": "m",
                                   "effort": "high", "commit": head, "started": started}
        assert {k: written[k] for k in ("items", "handoffs", "reference")} == record
        assert written["sizes"] == {"prompt": len((folder / "inputs.md").read_text()), "reference": None,
                                    "handoffs": 0}


def test_keep_handoff_writes_handoff_json(tmp_path):
    lines = [f"line {n}" for n in range(60)]
    folder = tmp_path / "plan" / "runs" / "01-x" / "20261203T100000Z" / "03-build-01.1"
    folder.mkdir(parents=True)
    (folder / "inputs.json").write_text(json.dumps({"call": CALLED}))
    expected = {"folder": "runs/01-x/20261203T100000Z/03-build-01.1", "label": "build-01.1", "phase": "01",
                "stage": "01.1", "model": "m", "effort": "high", "commit": "c0", "lines": lines}
    (folder / "report.json").write_text(json.dumps({**BUILT, "handoff": lines}))
    ctx, res = plan_ctx(tmp_path), {"folder": str(folder)}
    calls.keep_handoff(ctx, res, True)
    assert json.loads((folder / "handoff.json").read_text()) == {**expected, "failed": True}
    calls.keep_handoff(ctx, res)
    assert json.loads((folder / "handoff.json").read_text()) == {**expected, "failed": False}
    assert not (folder / "handoff.md").exists()
    # a --work folder outside the plan's runs still records the run's phase
    work = tmp_path / "elsewhere" / "03-build-01.1"
    work.mkdir(parents=True)
    for name in ("inputs.json", "report.json"):
        (work / name).write_text((folder / name).read_text())
    calls.keep_handoff(ctx, {"folder": str(work)})
    assert json.loads((work / "handoff.json").read_text()) == {
        **expected, "folder": "../elsewhere/03-build-01.1", "failed": False}
    empty = folder.parent / "04-fix-01.1"
    empty.mkdir()
    calls.keep_handoff(ctx, {"folder": str(empty)})
    (empty / "report.json").write_text(json.dumps({**BUILT, "handoff": []}))
    calls.keep_handoff(ctx, {"folder": str(empty)})
    assert [p.name for p in empty.iterdir()] == ["report.json"]


def test_call_folder_skips_claude_config(tmp_path):
    for name in ("claude-config", "01-x", "02-y"):
        (tmp_path / name).mkdir()
    (tmp_path / "stray.txt").write_text("")
    assert calls.call_folder(str(tmp_path), "z") == str(tmp_path / "03-z")
    only = tmp_path / "only"
    (only / "claude-config").mkdir(parents=True)
    assert calls.call_folder(str(only), "z") == str(only / "01-z")
