"""One model call's record check, gate errors, kept patch, report text and inputs.json, over fakes and a temporary
git repository."""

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
from pd.render.report import outcome_lines
from pd.services import calls
from pd.services.gate import Declined, Refused
from pd.services.run_context import Halt, context, gated

START = datetime.datetime(2026, 12, 3, 10, 0, tzinfo=datetime.UTC).timestamp()
RESETS = START + 3600
PAIR = {"name": "M high", "tool": "claude-code", "model": "m", "effort": "high", "cap_usd": 3.0, "premium": True,
        "asked": {"role": "build", "needs": {}, "steps": {"up": 1, "work": "01:01.1"}},
        "split": {"tool": "claude-code", "figures": {"claude-code": None, "codex": None},
                  "override": False, "kept": False, "unavailable": None}}
REPORT = "built\n\nProcess: the packet was long\nResult: done"


class FakeModels:
    """Each call runs the next scripted step on the call folder; a step returns (exit, report)."""

    def __init__(self, script):
        self.script = list(script)

    def call(self, guide, inputs, reference, pair, folder, limits):
        self.pairs = [*getattr(self, "pairs", []), pair]
        code, report, *structured = self.script.pop(0)(Path(folder))
        (Path(folder) / "stderr.txt").write_text("")
        return CallResult(code, 100, "unknown" if code == 9 else 0.5, 20, 7, "unknown", "unknown", report,
                          *structured, session_id="finished")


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


def refused(folder, tool):
    (folder.parents[4] / "a.txt").write_text("refused\n")
    if tool == "codex":
        (folder / "unavailable.json").write_text(json.dumps({"reason": "model-refused", "message": "unavailable"}))
        return 9, ""
    event = {"type": "rate_limit_event", "written_at": "2026-12-03T10:00:00Z", "rate_limit_info": {
        "status": "rejected", "unifiedWindows": {"five_hour": {"utilization": 1, "resetsAt": RESETS}}}}
    (folder / "stream.jsonl").write_text(json.dumps(event) + "\n")
    return 1, ""


def done(folder):
    return 0, REPORT, BUILT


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


def test_report_text():
    built = report_text("build", {**BUILT, "verified": {"ran": ["pytest"], "read": ["x.py"], "unverified": ["gui"]},
                                  "deviations": ["none really"]})
    for part in ("done", "`a.txt`: c", "met: i (h)", "none really", "- h", "the packet was long"):
        assert part in built
    # each verified item under its own case, and under no other
    sections = dict(part.split("\n\n", 1) for part in built.split("\n\n## ")[1:])
    titles = ("Verified by running", "Verified by reading only", "Could not verify")
    assert [sections[title].strip() for title in titles] == ["- pytest", "- x.py", "- gui"]
    stopped = report_text("fix", {**BUILT, "result": "stopped", "process": None,
                                  "reason": {"needs": "a ruling", "paths": ["b.py", "c.py"], "why": "outside the stage"}})
    assert all(part in stopped for part in ("stopped", "a ruling", "b.py", "c.py", "outside the stage")) and "Process" not in stopped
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


@pytest.mark.parametrize("tool,other,reason,returns", [
    ("claude-code", "codex", "exhausted", ", returns 2026-12-03 11:00 UTC"),
    ("codex", "claude-code", "model-refused", ""),
])
def test_call_writes_inputs_json(tmp_path, monkeypatch, capsys, tool, other, reason, returns):
    ctx, top, _, recorded = make_ctx(tmp_path, monkeypatch, [lambda f: refused(f, tool), done])
    split = {**PAIR["split"], "tool": tool}
    monkeypatch.setattr("pd.services.tools.offered_rows", lambda *a: [])
    monkeypatch.setattr(calls, "choose_tool", lambda ctx, role, pin, held, work: (other, {**split, "tool": other}))
    ctx.routing = SimpleNamespace(route=lambda role, needs, steps, tool: {**PAIR, "tool": tool, "model": f"m{steps['up']}"},
                                  charge=lambda *a: None)
    keys = {"tools": ("Read",), "deny_reads": ["private"], "deny_files": ["logs"], "load": {"needs": {}, "dims": {}}}
    res = calls.call(ctx, ask(session={"mode": "fork", "after": "old"}), {**PAIR, **keys, "tool": tool, "split": split})
    feed = capsys.readouterr().err
    assert feed.count(f"build-01.1 on {tool}: claude-code none, codex none") == 1
    assert feed.count(f"build-01.1 moved: {tool} {reason}{returns}; again on {other} m1 high") == 1
    assert (top / "a.txt").read_text() == "a\n"
    assert (res["pair"]["tool"], res["session"]["mode"], res["session"]["from"]) == (other, "new", None)
    assert {k: res["pair"][k] for k in keys} == keys and "json_schema" in res["pair"]
    moved, = recorded
    assert (moved.stage, moved.why, moved.tokens) == ("moved", f"build-01.1: {tool} {reason}", 100)
    assert (moved.cost, moved.cap) == ((0.5, 3.0) if tool == "claude-code" else (None, None))
    head = subprocess.run(["git", "-C", str(top), "rev-parse", "HEAD"], check=True, capture_output=True,
                          text=True).stdout.strip()
    record = calls.call_inputs(ctx, "01.1", "build", [])
    final, rejected = Path(res["folder"]), Path(res["folder"] + ".rejected-1")
    starts = [json.loads((f / "inputs.json").read_text())["call"]["started"] for f in (rejected, final)]
    assert starts == ["2026-12-03T10:00:00Z"] * 2 and res["started"] == starts[1]
    for folder, started, model in zip((rejected, final), starts, ("m", "m1")):
        written = json.loads((folder / "inputs.json").read_text())
        assert written["call"] == {"label": "build-01.1", "kind": "build", "stage": "01.1", "model": model,
                                   "effort": "high", "commit": head, "started": started}
        assert {k: written[k] for k in ("items", "handoffs", "reference")} == record
        assert written["sizes"] == {"prompt": len((folder / "inputs.md").read_text()), "reference": None,
                                    "handoffs": 0}


def test_report_lists_outcomes_without_a_test():
    writer = {"written": 2, "rejected": "", "covered": ["O2"], "skipped": [{"outcome": "O1", "why": "loud"}]}
    assert outcome_lines({}) == [] and outcome_lines({"tests": {"writer": None}}) == []
    assert outcome_lines({"tests": {"writer": writer}}) == [
        "Outcome tests: 2 written, 1 outcome(s) covered by existing tests", "Outcomes without a test:", "- O1: loud"]


def test_revise_clears_the_driver_mark_of_a_changed_brief(tmp_path, monkeypatch):
    seen = []

    def revise(folder):
        stages = {n: json.loads((folder.parents[3] / "01-x" / f"{n}.json").read_text()) for n in ("01.1", "01.2")}
        seen.extend("brief_by" in s["record"] for s in stages.values())
        path = folder.parents[3] / "01-x" / "01.1.json"
        path.write_text(json.dumps({**stages["01.1"], "brief": {"goal": "changed"}}))
        return 0, REPORT
    ctx, top, phase, _ = make_ctx(tmp_path, monkeypatch, [revise])
    for name in ("01.1", "01.2"):
        (phase / f"{name}.json").write_text(json.dumps({"brief": {"goal": "g"}, "record": {"brief_by": "driver"}}))
    (top / "plan" / "plan.json").write_text(json.dumps({"phases": [{"phase": "01", "dir": "01-x"}]}))
    git(top, "commit", "-q", "-am", "driven")
    calls.call(ctx, ask(kind="revise", label="revise-01", sid=None, keep_briefs=False), PAIR)
    records = [json.loads((phase / f"{n}.json").read_text())["record"] for n in ("01.1", "01.2")]
    assert seen == [False, False] and records == [{}, {"brief_by": "driver"}]


@pytest.mark.parametrize("exit, stalls, codex, reason", [
    (7, 1, None, "stalled"), (7, 0, None, None), (7, 1, "at-limit", None), (10, 1, None, None)],
    ids=["second-stall", "first-stall", "other-tool-out", "background-task"])
def test_a_second_stall_is_a_refusal_while_the_other_tool_can_take_the_call(tmp_path, exit, stalls, codex, reason):
    (tmp_path / "stream.jsonl").write_text("")
    status = {"claude-code": SimpleNamespace(reason=None), "codex": SimpleNamespace(reason=codex)}
    ctx = SimpleNamespace(tools=SimpleNamespace(status=lambda: status))
    refusal = calls.refused(ctx, "claude-code", exit, str(tmp_path), stalls)
    assert (refusal and refusal["reason"]) == reason


def test_a_call_moved_after_two_stalls_is_rerun_after_a_first_stall_on_the_new_tool(tmp_path, monkeypatch):
    ctx, *_ = make_ctx(tmp_path, monkeypatch, [lambda folder: (7, "")] * 3 + [done])
    status = {tool: SimpleNamespace(reason=None, until=None) for tool in ("claude-code", "codex")}
    ctx.tools = SimpleNamespace(status=lambda: status, mark_out=lambda *a: None)
    monkeypatch.setattr(calls, "choose_tool", lambda ctx, role, pin, held, work: ("codex", {**PAIR["split"], "tool": "codex"}))
    ctx.routing = SimpleNamespace(route=lambda role, needs, steps, tool: {**PAIR, "tool": tool}, charge=lambda *a: None)
    assert calls.call(ctx, ask(), PAIR)["exit"] == 0
    assert [pair["tool"] for pair in ctx.models.pairs] == ["claude-code"] * 2 + ["codex"] * 2
    kept = sorted(p.name.partition("build-01.1")[2] for p in Path(ctx.work).glob("*-build-01.1*"))
    assert kept == ["", ".rejected-1", ".stalled-1", ".stalled-2"]


def staged_and_worktree(top):
    staged = subprocess.run(["git", "-C", str(top), "show", ":a.txt"], check=True, capture_output=True, text=True)
    return staged.stdout, (top / "a.txt").read_text()


@pytest.mark.parametrize("tool, ends", [
    ("claude-code", ["refused"]), ("codex", ["refused"]), ("claude-code", ["stalled"]),
    ("claude-code", ["stalled", "stalled"])], ids=["claude-refused", "codex-refused", "stalled", "stalled-twice"])
def test_refused_or_stalled_call_leaves_the_users_work_as_it_was(tmp_path, monkeypatch, tool, ends):
    seen = []

    def spoiling(end):
        def step(folder):
            top = folder.parents[4]
            seen.append(staged_and_worktree(top))
            (top / "a.txt").write_text("call\n")
            git(top, "add", "a.txt")
            (top / "a.txt").write_text("after\n")
            return refused(folder, tool) if end == "refused" else (7, "")
        return step

    def last(folder):
        seen.append(staged_and_worktree(folder.parents[4]))
        return done(folder)

    ctx, top, *_ = make_ctx(tmp_path, monkeypatch, [*map(spoiling, ends), last])
    (top / "a.txt").write_text("staged\n")
    git(top, "add", "a.txt")
    (top / "a.txt").write_text("user\n")
    other = "codex" if tool == "claude-code" else "claude-code"
    status = {name: SimpleNamespace(reason=None, until=None) for name in (tool, other)}
    ctx.tools = SimpleNamespace(status=lambda: status, mark_out=lambda *a: None)
    monkeypatch.setattr("pd.services.tools.offered_rows", lambda *a: [])
    monkeypatch.setattr(calls, "choose_tool", lambda ctx, role, pin, held, work: (other, {**PAIR["split"], "tool": other}))
    ctx.routing = SimpleNamespace(route=lambda role, needs, steps, tool: {**PAIR, "tool": tool}, charge=lambda *a: None)
    split = {**PAIR["split"], "tool": tool}
    assert calls.call(ctx, ask(), {**PAIR, "tool": tool, "split": split})["exit"] == 0
    assert seen == [("staged\n", "user\n")] * (len(ends) + 1)
    assert staged_and_worktree(top) == ("staged\n", "user\n")
