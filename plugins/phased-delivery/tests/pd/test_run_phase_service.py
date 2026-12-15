"""O6, O8: the driver's loop over fake models and routing, with the real gate on a temporary git repository."""

import datetime
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_run_throughs as throughs

import pd.measure
from pd.effects.fakes import FakeClock
from pd.effects.models import CallResult
from pd.effects.system import Runner
from pd.render.inputs import failed_patch_line
from pd.rules.driver import Action
from pd.services import calls, run_phase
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
    """Phase 01-demo of stage 01.1 (src/one.txt) and two; the model calls follow script, each (top, folder) -> report
    or (exit, report)."""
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
        return CallResult(code, 100, 0.5, 20, 7, 0, 1, report, structured(pair, report))

    def inputs(_ctx, sid, kind, extra):
        extras.append((kind, sid, list(extra)))
        lines = [f"- {kind} {sid}", *extra]
        return {"items": [{"name": "line", "source": "fake", "text": t} for t in lines], "handoffs": [], "reference": []}

    ctx.models = SimpleNamespace(call=model_call)
    ctx.routing = SimpleNamespace(premium_cap=lambda: 1.0, stale=lambda: None, charge=lambda *a: None, route=lambda
                                  role, needs, asked: {"name": "M", "model": f"m{asked.get('up', 0)}", "effort": "high",
                                                       "cap_usd": 3.0, "premium": False})
    ctx.planning = SimpleNamespace(check_phase=lambda *a: (0, []), render_plan=ctx.planning.render_plan,
                                   relocate=ctx.planning.relocate)
    monkeypatch.setattr(calls, "call_inputs", inputs)
    monkeypatch.setattr(run_phase, "call_inputs", inputs)
    return ctx, top, plan / "01-demo", extras


def structured(pair, report):
    """The structured report a schema kind's scripted Result line stands for, None for any other kind."""
    if "json_schema" not in pair or not report:
        return None
    if "verdict" in pair["json_schema"]["properties"]:  # conformance and structure
        return {"verdict": report.removeprefix("Verdict: "), "findings": [], "handoff": [], "process": None}
    word, _, why = report.splitlines()[-1].removeprefix("Result: ").partition(": ")
    base = {"files": [], "verified": {"ran": [], "read": [], "unverified": []}, "deviations": [], "handoff": [],
            "process": None}
    if "done_when" not in pair["json_schema"]["properties"]:  # prepare and revise
        return {**base, "result": word, "level": None, "reason": None}
    reason = {"needs": "a ruling", "paths": [], "why": why} if word == "stopped" else None
    return {**base, "result": word, "reason": reason, "done_when": []}


def writes(path, text, report="Result: done"):
    def step(top, _folder):
        (top / path).parent.mkdir(parents=True, exist_ok=True)
        (top / path).write_text(text)
        return report
    return step


def review(_top, _folder):
    return "Verdict: ready"


def test_loop_over_fakes(tmp_path, monkeypatch, capsys):
    def stray(top, folder):  # exits 0 but edits an outside path: the gate runs no checks
        writes("src/stray.txt", "x\n")(top, folder)
        return writes("src/two.txt", "two\n")(top, folder)

    script = [lambda top, folder: "Nothing to change.\nResult: unchanged", writes("src/one.txt", "one\n"), stray,
              writes("src/two.txt", "two\n"), review, review]
    ctx, top, phase, _ = make_ctx(tmp_path, monkeypatch, [{"status": "open", "text": "t", "evidence": "e"}],
                                  stage("Write two", "after 01.1", "src/two.txt", "test -f src/two.txt"), script)
    assert run_phase.run(ctx) == 0
    out, err = capsys.readouterr()
    assert git(top, "log", "--format=%s").splitlines()[1:] == ["01.2 Write two", "01.1 Write one", "base"]
    record = json.loads((phase / "phase.json").read_text())["record"]
    assert record["built"] and [x["stage"] for x in record["runs"]] == ["prepare", "review", "review"]
    wanted = ["[driver-script] phase 01-demo: start", "[driver-script] prepare: an open assumption", "[driver-script] stage 01.1: build",
              "[driver-script] stage 01.1: checks", "[check-01.1-script] $ grep -qx one src/one.txt", "[check-01.1-script] exit 0",
              "[driver-script] stage 01.1: accepted", "[driver-script] stage 01.2: build",
              "[driver-script] stage 01.2: failed, outside: src/stray.txt", "[driver-script] stage 01.2: checks",
              "[driver-script] stage 01.2: accepted", "[driver-script] review: start",
              "[driver-script] review round 1: 0 findings", "[driver-script] finish: built"]
    lines = err.splitlines()
    assert lines.count("[driver-script] stage 01.2: checks") == 1, err
    assert [lines.index(x) for x in wanted] == sorted(lines.index(x) for x in wanted), err
    report = out.splitlines()
    assert report[:6] == ["Phase 01-demo", "Stages:", "- 01.1: done", "- 01.2: done", "Review findings:", "none"]
    assert {"Halt: none", "Prepare: run", "Codex: off (driver version 1)"} <= set(report)
    assert any(x.startswith("Time: builds 0m 0s, checks 0m 0s, prepare 0m 0s, review 0m 0s, model 0m 42s")
               for x in report), out
    assert "Reads: 0 lines beyond the pack, 6 test runs in 6 calls" in report
    assert run_phase.run(ctx) == 0 and "[driver-script]" not in capsys.readouterr().err  # built: the report only


def test_review_record_why(tmp_path, monkeypatch):
    ctx, _top, phase, _ = make_ctx(tmp_path, monkeypatch, [], stage("Two", "after 01.1", "src/two.txt", "true"), [])
    ctx.gate.start()
    blocking = {"type": "bug", "severity": "blocking", "stage": "01.1", "file": "a", "line": 1, "evidence": "e",
                "action": "fix", "size": None, "kind": None, "level": None}
    report = {"verdict": "not-ready", "findings": [blocking], "handoff": [], "process": None}
    res = {"exit": 0, "tokens": 10, "cost": 0.5, "seconds": 3, "started": "2026-12-04T10:00:00Z", "report": report}
    pair = {"name": "M", "model": "m", "effort": "high", "cap_usd": 3.0, "premium": False}
    calls.record_charged(ctx, "review", pair, res, {})
    [run] = json.loads((phase / "phase.json").read_text())["record"]["runs"]
    assert (run["stage"], run["why"]) == ("review", "not-ready, 1 blocking")


def test_failed_patch_kept(tmp_path, monkeypatch, capsys):
    def brief_edit(top, folder):
        stage_file = top / "docs/plan/01-demo/01.1.json"
        stage_file.write_text(stage_file.read_text().replace("Write one", "Write 1"))
        return writes("src/one.txt", "one\n")(top, folder)

    def refused(top, folder):
        (folder / "stream.jsonl").write_text(json.dumps({"type": "rate_limit_event", "written_at": "2026-12-04T09:59:00Z",
                                                         "rate_limit_info": {"status": "rejected", "unifiedWindows": {
                                                             "five_hour": {"utilization": 1, "resetsAt": START - 60}}}}))
        writes("src/one.txt", "refused\n")(top, folder)
        return 1, ""

    # the refused call's rerun stops though its checks pass; the reviser revises, and the retry builds it
    script = [writes("src/one.txt", "bad\n"), brief_edit, refused,
              writes("src/one.txt", "one\n", "Result: stopped: the brief is unclear"),
              lambda top, folder: "Result: revised", writes("src/one.txt", "one\n")]
    ctx, top, phase, extras = make_ctx(tmp_path, monkeypatch, [], stage("Two", "after 01.1", "src/two.txt", "true",
                                                                       session_only=True), script)
    assert run_phase.run(ctx) == 10
    work = Path(ctx.work)
    failed, rejected, stopped = (work / f"0{n}-build-01.1" / "failed.patch" for n in (1, 2, 3))
    assert "new file mode" in failed.read_text() and "+bad" in failed.read_text()  # an untracked file
    assert "+one" in rejected.read_text() and "+one" in stopped.read_text()
    # each build builds its inputs once, for routing its pair and for its call
    assert [x[2] for x in extras if x[0] == "build"] == [[], [failed_patch_line(str(failed))],
                                                         [failed_patch_line(str(rejected))],
                                                         [failed_patch_line(str(stopped))]]
    assert not list(work.glob("*.rejected-1/failed.patch")) and (work / "03-build-01.1.rejected-1").is_dir()
    assert git(top, "log", "-1", "--format=%s").strip() == "01.1 Write one"
    record = json.loads((phase / "phase.json").read_text())["record"]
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
    # once a stage has an attempt, start does not relocate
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


def brief_repo(tmp_path):
    """A repository whose stage 01.1 is an outline brief; (repo, the brief draft adding a permissions load fact,
    the ids of the items its items step lists, their answers)."""
    files = [{"path": p, "action": "create", "role": "a file", "lines": "under 30"}
             for p in ("src/one.txt", "src/a.py", "src/b.py", "src/c.py")]
    load = {"pattern": {"where": "src/base.txt:1", "shows": "base"}, "choices": [], "semantics": [],
            "relies_on": [{"where": "src/base.txt:1", "shows": "base", "fact": "one is base's sibling"}],
            "after_run": False, "retires": []}
    full = {**{k: v for k, v in throughs.STAGES["01.1"]["brief"].items() if k != "model_basis"}, "files": files,
            "load": load, "kind": "interfaces"}
    outline = {**{k: full[k] for k in ("revision", "title", "kind", "order", "files", "provides", "uses", "load",
                                       "tests")}, "answers": []}
    plan = {**throughs.PLAN, "format": 3, "outcomes": [{**throughs.PLAN["outcomes"][0], "phase": "01"}],
            "phases": [{**throughs.PLAN["phases"][0], "kind": "work", "provides": [],
                        "files": [{k: f[k] for k in ("path", "action", "lines")} for f in files]},
                       {"phase": "02", "dir": "02-docs", "name": "Docs", "kind": "docs", "depends_on": ["01"]}]}
    repo = throughs.make_repo(tmp_path, {"01.1": {"brief": outline, "record": {}}}, plan,
                              {"02-docs/phase.json": throughs.PHASE_JSON, "02-docs/02.1.json": throughs.docs_stage()})
    throughs.full_table(repo)
    union = ["k1", "k2", "c1", "c2", "c3"]  # k1 and c1 to c3 listed from the outline, k2 the permissions fact
    answers = [throughs.item_answer(i, "keep" if i[0] == "c" else "kept", "the split costs more") for i in union]
    return repo, {**full, "load": {**load, "semantics": ["permissions"]}}, union, answers


def test_brief_items_step_lists_the_drafts_items(tmp_path):
    """O1: the brief draft adds a permissions load fact that raises its tier; the items step lists the items listed
    from the outline and those the draft adds, and its answers are accepted with no retry."""
    repo, draft, union, answers = brief_repo(tmp_path)
    throughs.drive(repo, [{"structured": {"brief": draft}}, {"structured": {"item_answers": answers}},
                          throughs.REVISED_NOTHING], table=throughs.PLUGIN / "models.json")
    [asked] = throughs.call_inputs(tmp_path / "work", "brief-01.1-items")
    bullets = [json.loads(x.removeprefix("  - ")) for x in asked.splitlines() if x.startswith("  - {")]
    items = throughs.read(repo, "01.1.json")["record"]["items"]
    assert "- Step: items" in asked and sorted(b["id"] for b in bullets) == sorted(union), asked
    listed = sorted(({k: x[k] for k in ("id", "kind", "evidence", "rule", "file")} for x in items), key=str)
    assert listed == sorted(bullets, key=str), items
    assert all(x["answer"]["verdict"] for x in items), items
    runs = [x for x in json.loads((repo / throughs.PLAN_DIR / "planning.json").read_text())["runs"]
            if x["stage"] == "01.1"]
    assert [(x["step"], x["result"]) for x in runs] == [("draft", "drafted"), ("items", "accepted")], runs
    assert not runs[-1]["gate"], runs


def test_brief_retry_resumes_the_failed_session(tmp_path):
    """A brief whose first draft fails its gate is retried by a call resuming that session on the same model, effort
    and tier; the retry draft adds a load fact, so an items step in its session precedes the one gate."""
    repo, draft, _union, answers = brief_repo(tmp_path)
    plain = {**draft, "load": {**draft["load"], "semantics": []}}
    throughs.drive(repo, [{"structured": {"brief": {**plain, "title": "Renamed"}}}, {"structured": {"brief": draft}},
                          {"structured": {"item_answers": answers}}, throughs.REVISED_NOTHING],
                   table=throughs.PLUGIN / "models.json")
    runs = [x for x in json.loads((repo / throughs.PLAN_DIR / "planning.json").read_text())["runs"]
            if x["stage"] == "01.1"]
    assert [(x["step"], x["result"]) for x in runs] == [("draft", "failed"), ("retry", "drafted"),
                                                         ("items", "accepted")], runs
    assert len({(x["model"], x["effort"], x["tier"], x["session"]) for x in runs}) == 1, runs
    log = (tmp_path / "claude.log").read_text().splitlines()[1:4]
    assert [x.count("--resume") for x in log] == [0, 1, 1], log
    assert "- Step: items" in throughs.call_inputs(tmp_path / "work", "brief-01.1-items")[0]


def sessions_run(tmp_path, last):
    """A phase run in tmp_path of a brief with its items step, a build, a review finding on it and its fix taking
    last, each fake claude call writing a session file under its CLAUDE_CONFIG_DIR: (result, stage 01.1's record)."""
    repo, draft, _union, answers = brief_repo(tmp_path)
    paths = ("src/one.txt", "src/a.py", "src/b.py", "src/c.py")
    build = {"files": dict.fromkeys(paths, "one\n"), "structured": throughs.build_report(*paths)}
    steps = [{"structured": {"brief": draft}}, {"structured": {"item_answers": answers}}, throughs.REVISED_NOTHING,
             build, throughs.WRITER, throughs.review_step(findings=[throughs.CONFORMANCE]), *throughs.PRACTICE, last]
    # as claude, the session file is named by the id of --session-id or --resume, read from this call's argv
    session = ('python3 -c \'import json, os; '
               'a = json.loads(open(os.environ["FAKE_CLAUDE_PLAN"] + ".calls").readlines()[-1]); '
               'i = next((a[a.index(f) + 1] for f in ("--session-id", "--resume") if f in a), str(os.getpid())); '
               'p = os.path.join(os.environ["CLAUDE_CONFIG_DIR"], "projects", "repo"); os.makedirs(p, exist_ok=True); '
               'open(os.path.join(p, i + ".jsonl"), "w")\'')
    result = throughs.drive(repo, [{**s, "run": [session]} for s in steps], table=throughs.PLUGIN / "models.json")
    return result, throughs.read(repo, "01.1.json")["record"]


def test_phase_sessions_deleted_after_accepted_and_halted_runs(tmp_path, monkeypatch):
    """O10: with CLAUDE_CONFIG_DIR at a user folder, a run whose fix forks its build's session leaves no session
    file in that folder and no claude-config folder, accepted or halted; the fix attempt records the fork's own id."""
    user = tmp_path / "user-config"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(user))
    fixed = {"files": {"src/one.txt": "one, fixed\n"}, "structured": throughs.build_report("src/one.txt")}
    for name, last, code in (("accepted", fixed, 0), ("halted", {"structured": throughs.stopped_report("cannot")}, 10)):
        result, record = sessions_run(tmp_path / name, last)
        assert result.returncode == code, result.stderr
        assert list(user.rglob("*.jsonl")) == [] and list((tmp_path / name).rglob("claude-config")) == []
        build, fix = (next(a for a in record["attempts"] if a["fix"] is f) for f in (False, True))
        assert build["session"]["mode"] == "new" and fix["session"]["mode"] == "fork", record["attempts"]
        assert fix["session"]["from"] == build["session"]["id"] != fix["session"]["id"]
        argv = (tmp_path / name / "claude.log").read_text().splitlines()
        assert len([x for x in argv if f"--resume {build['session']['id']} --fork-session" in x]) == 1, argv
