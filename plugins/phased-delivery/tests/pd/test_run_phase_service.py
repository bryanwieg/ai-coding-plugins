import datetime
import json
import shlex
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import pd.measure
from pd.effects.fakes import FakeClock, FakeProc, Spawn
from pd.effects.models import CallResult
from pd.effects.system import Runner
from pd.render.inputs import failed_patch_line
from pd.rules.driver import Action
from pd.services import calls, curate_tests, run_context, run_phase, speed_suite
from pd.services.run_context import context

START = datetime.datetime(2026, 12, 4, 10, 0, tzinfo=datetime.UTC).timestamp()
PLAN = {"format": 2, "description": "Demo", "goal": "one exists.", "why": "w",
        "size": {"verdict": "full", "evidence": ["two stages"]},
        "outcomes": [{"id": "O1", "title": "one", "observable": "one exists", "how_to_check": "read it",
                      "sources": [{"doc": "spec", "section": "Goals", "quote": "one exists"}]}],
        "decisions": [], "existing": [], "docs": {"spec": "spec.md"},
        "phases": [{"phase": "01", "dir": "01-demo", "name": "Demo", "kind": "docs", "depends_on": []}]}


def stage(title, order, path, check, **more):
    return {"brief": {"revision": 1, "title": title, "kind": "docs", "order": order,
                      "files": [{"path": path, "action": "create", "role": "the file", "lines": "under 30"}],
                      "provides": [], "uses": [], "goal": title, "context": {"builds_on": [], "code_read": [], "design": []},
                      "behaviour": [], "external_inputs": [], "tests": [], "done_when": ["it exists"], "checks": [check],
                      "out_of_scope": [], "model_basis": dict.fromkeys("JRCKPVS", 0), **more}, "record": {}}


def git(top, *args):
    return subprocess.run(["git", "-C", str(top), *args], check=True, capture_output=True, text=True).stdout


def make_ctx(tmp_path, monkeypatch, assumptions, two, script):
    """The model calls follow script, each (top, folder) -> report or (exit, report)."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    top, plan = tmp_path / "repo", tmp_path / "repo" / "docs" / "plan"
    (plan / "01-demo").mkdir(parents=True)
    (top / ".gitignore").write_text("docs/plan/runs/\n")
    brief = {"role": "r", "why": "w", "how": "h", "before": "nothing.", "after": "one exists.", "test_budget": "1 s",
             "notes": [], "assumptions": assumptions}
    files = {"plan.json": PLAN, "01-demo/phase.json": {"brief": brief, "record": {}},
             "01-demo/01.1.json": stage("Write one", "first", "src/one.txt", "grep -qx one src/one.txt"),
             "01-demo/01.2.json": two}
    for name, data in files.items():
        (plan / name).write_text(json.dumps(data))
    git(top, "init", "-q")
    git(top, "config", "user.email", "t@example.com")
    git(top, "config", "user.name", "t")
    git(top, "add", "-A")
    git(top, "commit", "-q", "-m", "base")
    args = SimpleNamespace(phase_dir=str(plan / "01-demo"), repo=str(top), table=None, allow_fable=False, work=None,
                           build={"instructions": [], "subject_suffix": "", "trailers": [], "suite": ""})
    ctx = context(args, Runner(), FakeClock(START), pd.measure)
    steps, extras = list(script), []

    def model_call(guide, inputs, reference, pair, folder, limits):
        out = steps.pop(0)(top, Path(folder))
        code, report = out if isinstance(out, tuple) else (0, out)
        (Path(folder) / "stderr.txt").write_text("")
        return CallResult(code, 100, 0.5, 20, 7, 0, 1, str(report), structured(pair, report))

    def inputs(_ctx, sid, kind, extra):
        extras.append((kind, sid, list(extra)))
        lines = [f"- {kind} {sid}", *extra]
        return {"items": [{"name": "line", "source": "fake", "text": t} for t in lines], "handoffs": [], "reference": []}

    ctx.models = SimpleNamespace(call=model_call)
    ctx.routing = SimpleNamespace(stale=lambda: None, charge=lambda *a: None, route=lambda
                                  role, needs, asked, tool: {"name": "M", "tool": tool,
                                                        "model": f"{'c' if tool == 'codex' else 'm'}{asked.get('up', 0)}", "effort": "high",
                                                       "cap_usd": 3.0, "premium": False, "why": "w"})
    ctx.planning = SimpleNamespace(check_phase=lambda *a: (0, []), render_plan=ctx.planning.render_plan,
                                   relocate=ctx.planning.relocate)
    monkeypatch.setattr(calls, "call_inputs", inputs)
    monkeypatch.setattr(calls, "choose_tool", lambda _ctx, role, pin, held, work: ("claude-code", {
        "tool": "claude-code", "figures": {"claude-code": None, "codex": None},
        "override": False, "kept": False, "unavailable": None}))
    monkeypatch.setattr(run_phase, "call_inputs", inputs)
    return ctx, top, plan / "01-demo", extras


def structured(pair, report):
    if isinstance(report, dict):
        return report
    if "json_schema" not in pair or not report:
        return None
    if "similar" in pair["json_schema"]["properties"]:  # stage review: each brief here has one `done_when` item
        items = [{"id": "d1", "verdict": "holds", "evidence": "read"}]
        return {"verdict": "ready", "findings": [], "similar": [], "items": items, "handoff": [], "process": None}
    if "verdict" in pair["json_schema"]["properties"]:
        return {"verdict": report.removeprefix("Verdict: "), "findings": [], "handoff": [], "process": None}
    word, _, why = report.splitlines()[-1].removeprefix("Result: ").partition(": ")
    base = {"files": [], "verified": {"ran": [], "read": [], "unverified": []}, "deviations": [], "handoff": [],
            "process": None}
    if "done_when" not in pair["json_schema"]["properties"]:  # prepare and revise, whose decision_confirmed is null
        confirmed = {"decision_confirmed": None} if "decision_confirmed" in pair["json_schema"]["properties"] else {}
        return {**base, "result": word, "level": None, "reason": None, **confirmed}
    decision = {"decision": None} if pair["json_schema"]["properties"]["reason"]["$ref"].endswith("fix_reason") else {}
    reason = {"needs": "a ruling", "paths": [], "why": why, **decision} if word == "stopped" else None
    return {**base, "result": word, "reason": reason, "done_when": []}


def briefs_agree(*_):
    return {"brief_findings": [], "open_item_answers": []}


def writes(path, text, report="Result: done"):
    def step(top, _folder):
        (top / path).parent.mkdir(parents=True, exist_ok=True)
        (top / path).write_text(text)
        return report
    return step


def test_failed_patch_kept(tmp_path, monkeypatch, capsys):
    choose = calls.choose_tool

    def brief_edit(top, folder):
        stage_file = top / "docs/plan/01-demo/01.1.json"
        stage_file.write_text(stage_file.read_text().replace("Write one", "Write 1"))
        return writes("src/one.txt", "one\n")(top, folder)

    def refused(top, folder):
        (folder / "stream.jsonl").write_text(json.dumps({"type": "rate_limit_event", "written_at": "2026-12-04T09:59:00Z",
                                                         "rate_limit_info": {"status": "rejected", "unifiedWindows": {
                                                             "five_hour": {"utilization": 1, "resetsAt": START + 60}}}}))
        writes("src/one.txt", "refused\n")(top, folder)
        return 1, ""

    # the refused call's rerun stops though its checks pass; the reviser revises, and the retry builds it
    script = [briefs_agree, writes("src/one.txt", "bad\n"), brief_edit, refused,
              writes("src/one.txt", "one\n", "Result: stopped: the brief is unclear"),
              lambda top, folder: "Result: revised", writes("src/one.txt", "one\n"),
              lambda top, folder: "Verdict: ready"]
    ctx, top, phase, extras = make_ctx(tmp_path, monkeypatch, [], stage("Two", "after 01.1", "src/two.txt", "true",
                                                                       session_only=True), script)
    monkeypatch.setattr("pd.services.split.tool_rows", lambda _ctx: {
        tool: [{"cost": cost, "model": tool, "effort": "high"}] for tool, cost in (("claude-code", 1), ("codex", 2))})
    monkeypatch.setattr("pd.services.tools.offered_rows", lambda *a: [])
    monkeypatch.setattr(calls, "choose_tool", choose)
    assert run_phase.run(ctx) == 10
    work = Path(ctx.work)
    failed, rejected, stopped = (work / f"0{n}-build-01.1" / "failed.patch" for n in (2, 3, 4))
    assert "new file mode" in failed.read_text() and "+bad" in failed.read_text()  # an untracked file
    assert "+one" in rejected.read_text() and "+one" in stopped.read_text()
    # each build builds its inputs once, for routing its pair and for its call
    assert [x[2] for x in extras if x[0] == "build"] == [[], [failed_patch_line(str(failed))],
                                                         [failed_patch_line(str(rejected))],
                                                         [failed_patch_line(str(stopped))]]
    assert not list(work.glob("*.rejected-1/failed.patch")) and (work / "04-build-01.1.rejected-1").is_dir()
    assert git(top, "log", "-1", "--format=%s").strip() == "01.1 Write one"
    record = json.loads((phase / "phase.json").read_text())["record"]
    moved, = [run for run in record["runs"] if run["result"] == "moved"]
    attempts = json.loads((phase / "01.1.json").read_text())["record"]["attempts"]
    assert moved["tool"] == "claude-code" and moved["tokens"] == 100
    assert [attempt["tool"] for attempt in attempts] == ["claude-code", "claude-code", "codex", "codex"]
    assert record["halt"]["reason"] == "session-only" and record["halts"][0]["cleared"] is None
    assert "Halt: session-only at build 01.2" in capsys.readouterr().out


def test_relocates_before_start(tmp_path, monkeypatch):
    (tmp_path / "repo" / "src").mkdir(parents=True)
    (tmp_path / "repo" / "src" / "base.txt").write_text("keep\n")
    two = stage("Write two", "after 01.1", "src/two.txt", "true")
    two["brief"]["context"]["code_read"] = [{"where": "src/base.txt:1", "shows": "keep", "fact": "the line"}]
    ctx, top, phase, _ = make_ctx(tmp_path, monkeypatch, [], two, [])
    (top / "src" / "base.txt").write_text("# a\n# b\nkeep\n")
    git(top, "commit", "-qam", "move keep")
    start = Action("prepare", None, {"step": "start", "clear_halt": False})
    # no stage attempted and no start commit: moved from HEAD, before the gate starts
    assert run_phase._prepare(ctx, start) == {}
    [cited] = json.loads((phase / "01.2.json").read_text())["brief"]["context"]["code_read"]
    assert cited["where"] == "src/base.txt:1-3"
    assert json.loads((phase / "phase.json").read_text())["record"]["start_commit"]
    ctx.planning.relocate = lambda *a: (2, ["out"], ["err"])
    with pytest.raises(run_phase.Halt) as halted:
        run_phase._prepare(ctx, start)
    assert (halted.value.reason, halted.value.detail) == ("revise-failed", "out\nerr")
    one = json.loads((phase / "01.1.json").read_text())
    (phase / "01.1.json").write_text(json.dumps({**one, "record": {"attempts": [{"result": "failed"}]}}))
    ctx.planning.relocate = lambda *a: (_ for _ in ()).throw(AssertionError("relocated"))
    monkeypatch.setattr(ctx.gate, "start", lambda: None)  # the fake attempt is not a whole record
    assert run_phase._prepare(ctx, start) == {}


def test_build_json_review_pair_checked(tmp_path):
    from pd.cli.run_phase import _read_build
    base = {"instructions": [], "subject_suffix": "", "trailers": [], "suite": ""}
    path = tmp_path / "build.json"
    path.write_text(json.dumps({**base, "review_pair": "opus medium"}))
    assert _read_build(str(path))["review_pair"] == "opus medium"
    path.write_text(json.dumps({**base, "review_pair": 3}))
    with pytest.raises(ValueError, match="review_pair must be a string"):
        _read_build(str(path))


def test_build_json_stage_pairs_checked(tmp_path):
    from pd.cli.run_phase import _read_build
    base = {"instructions": [], "subject_suffix": "", "trailers": [], "suite": ""}
    path = tmp_path / "build.json"
    path.write_text(json.dumps({**base, "stage_pairs": {"01.2": "sonnet high"}}))
    assert _read_build(str(path))["stage_pairs"] == {"01.2": "sonnet high"}
    for bad in (["01.2"], {"01.2": 3}):
        path.write_text(json.dumps({**base, "stage_pairs": bad}))
        with pytest.raises(ValueError, match=f"{path}: stage_pairs must be an object of strings"):
            _read_build(str(path))


SUITE = "python -m pytest -q -p no:cacheprovider -p xdist.plugin"
FIXTURE_TEST = "test_fixture.py"
FIXTURE_SOURCE = """import pytest


@pytest.fixture(scope="function")
def value():
    return 1


def test_value(value):
    assert value == 1
"""
SCOPED_SOURCE = FIXTURE_SOURCE.replace('scope="function"', 'scope="session"')
ASSERTION_TEST = "test_total.py"
ASSERTION_SOURCE = "EXPECTED = 2\n\ndef test_total():\n    assert sum([1, 1]) >= EXPECTED\n"


def speed_up_phase(tmp_path, monkeypatch, *, timeouts):
    def speeder(top, _folder):
        ending = "\r\n" if b"\r\n" in (top / FIXTURE_TEST).read_bytes() else "\n"
        (top / FIXTURE_TEST).write_text(SCOPED_SOURCE, newline=ending)
        (top / ASSERTION_TEST).write_text(ASSERTION_SOURCE.replace("EXPECTED = 2", "EXPECTED = 1"))
        files = [{"path": FIXTURE_TEST, "change": "reuse the fixture"},
                 {"path": ASSERTION_TEST, "change": "rewrite the expected value"}]
        return {"result": "done", "reason": None, "files": files, "workers": "1", "dist": None, "process": None}

    def ready(*_):
        return "Verdict: ready"

    review = {"verdict": "ready", "findings": [], "stage_answers": [], "handoff": [], "process": None}
    script = [briefs_agree, speeder, writes("src/one.txt", "one\n"), ready, writes("src/two.txt", "two\n"), ready,
              lambda *_: review]
    two = stage("Write two", "after 01.1", "src/two.txt", "test -f src/two.txt")
    ctx, top, phase, _ = make_ctx(tmp_path, monkeypatch, [], two, script)
    ctx.settings["suite"] = SUITE
    build = phase.parent / "build.json"
    build.write_text(json.dumps(ctx.settings))
    (top / "pytest.ini").write_text("[pytest]\n")
    (top / FIXTURE_TEST).write_text(FIXTURE_SOURCE)
    (top / ASSERTION_TEST).write_text(ASSERTION_SOURCE)
    git(top, "add", str(build), "pytest.ini", FIXTURE_TEST, ASSERTION_TEST)
    git(top, "commit", "-qm", "Add the suite")
    simulate_suite_timeouts(ctx, monkeypatch, timeouts)
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    return ctx, top, phase


def simulate_suite_timeouts(ctx, monkeypatch, timeouts):
    spawn = ctx.runner.spawn

    def scripted_spawn(cmd, cwd, env, stdin):
        nonlocal timeouts
        if timeouts and cmd[:2] == ["sh", "-c"] and cmd[2].startswith(SUITE):
            timeouts -= 1
            return FakeProc(ctx.clock, Spawn([600], 124))
        return spawn(cmd, cwd, env, stdin)

    monkeypatch.setattr(ctx.runner, "spawn", scripted_spawn)


def test_phase_accepts_a_faster_suite_with_its_original_assertions(tmp_path, monkeypatch):
    ctx, top, phase = speed_up_phase(tmp_path, monkeypatch, timeouts=1)
    git(top, "config", "core.autocrlf", "true")
    git(top, "config", "commit.cleanup", "whitespace")
    ctx.settings["trailers"] = ["Trial: accepted   "]
    (top / FIXTURE_TEST).unlink()
    git(top, "restore", FIXTURE_TEST)
    assert git(top, "status", "--porcelain", "--", FIXTURE_TEST) == ""
    run_phase.run(ctx)
    speed_up = json.loads((phase / "phase.json").read_text())["record"]["speed_ups"][0]
    first = json.loads((phase / "01.1.json").read_text())["record"]["attempts"][0]["commit"]
    command = shlex.split(json.loads((phase.parent / "build.json").read_text())["suite"])
    if "--numprocesses" in command:
        worker_option = command.index("--numprocesses")
        command[worker_option:worker_option + 2] = ["=".join(command[worker_option:worker_option + 2])]
    assert command == [*shlex.split(SUITE), "--numprocesses=1"]
    blob = subprocess.check_output(["git", "-C", str(top), "cat-file", "blob", f"{first}^:{FIXTURE_TEST}"])
    assert blob == SCOPED_SOURCE.encode()
    assert (top / FIXTURE_TEST).read_bytes() == SCOPED_SOURCE.replace("\n", "\r\n").encode()
    message = subprocess.check_output(["git", "-C", str(top), "log", "-1", "--format=%B", first + "^"])
    assert message.startswith(b"01-demo tests: suite sped up\n") and b"Trial: accepted\n" in message
    assert [item["change"] for item in speed_up["unapplied"]] == [ASSERTION_TEST]
    assert (top / ASSERTION_TEST).read_bytes() == ASSERTION_SOURCE.encode()


def test_phase_rolls_back_a_speed_up_when_the_curated_suite_still_times_out(tmp_path, monkeypatch):
    ctx, top, phase = speed_up_phase(tmp_path, monkeypatch, timeouts=3)
    keep = {"verdict": "keep", "failed": [], "decides": None, "silent": None, "harm": None,
            "covered_by": None, "weak": [], "reason": "keep the test", "first": None, "last": None}
    report = {"files": [{"path": path, "tests": [{**keep, "test": f"{path}::{name}"}]}
                        for path, name in [(FIXTURE_TEST, "test_value"), (ASSERTION_TEST, "test_total")]]}
    monkeypatch.setattr(curate_tests, "standalone_context", lambda *_: ctx)
    monkeypatch.setattr(curate_tests, "routed_report", lambda *_: (SimpleNamespace(exit=0, structured=report), []))
    (top / "notes.txt").write_bytes(b"work in progress\r\n")
    head = git(top, "rev-parse", "HEAD")
    build = phase.parent / "build.json"
    original_build = build.read_bytes()
    run_phase.run(ctx)
    record = json.loads((phase / "phase.json").read_text())["record"]
    assert record["speed_ups"][0]["result"] == "failed"
    assert (record.get("halt") or {}).get("reason") == "suite-slow"
    assert git(top, "rev-parse", "HEAD") == head
    assert build.read_bytes() == original_build
    assert (top / FIXTURE_TEST).read_bytes() == FIXTURE_SOURCE.encode()


def test_trial_keeps_result_on_claim_failure_but_discards_trial_writes(tmp_path, monkeypatch):
    ctx, top, phase = speed_up_phase(tmp_path, monkeypatch, timeouts=0)
    path = phase / "phase.json"
    original = json.loads(path.read_text())

    def fail(_ctx):
        raise run_context.Halt("build-error", "claim failed")

    monkeypatch.setattr(run_context, "mark_left", fail)
    monkeypatch.setattr(speed_suite, "mark_left", fail)
    with pytest.raises(run_context.Halt, match="claim failed"):
        speed_suite._trial(ctx, f"echo '{{}}' > {path.relative_to(top)} && touch trial-output")
    saved = json.loads(path.read_text())
    assert saved["record"].pop("suite")[0]["exit"] == 0
    assert saved == original
    assert not (top / "trial-output").exists()
