"""planner_call against a fake claude or codex in a temporary repository: the session a stalled draft's rerun takes,
a codex call's schema and answer, the calls it rejects and the files its commands open."""
import json
import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import refused_for_usage
from test_run_plan import LEVEL1, base, plan, repo  # noqa: F401  (base and repo are fixtures)
from test_run_throughs import fake_env, git

from pd.effects.models import Models
from pd.effects.stream_reads import measures
from pd.effects.system import Clock, Git, Runner
from pd.services.models import Routing
from pd.services.plan_revise import answered
from pd.services.planner_call import planner_call
from pd.services.run_context import Halt
from pd.services.run_plan import _step
from pd.services.tools import RunTools

TABLE = Path(__file__).resolve().parents[2] / "models.json"
PAIR = {"name": "opus high", "model": "opus", "effort": "high", "step": 2, "premium": False, "cap_usd": 5.0,
        "tool": "claude-code",
        "split": {"tool": "claude-code", "figures": {"claude-code": None, "codex": None},
                  "override": False, "kept": False, "unavailable": None}}
PLAN = {"phases": []}


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    """A repository with app/views.py committed and an empty plan folder; the call's context for that folder."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))  # no status line reading
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    top = tmp_path / "repo"
    (top / "app").mkdir(parents=True)
    (top / "plan").mkdir()
    (top / "app" / "views.py").write_text("def login():\n    return render()\n")
    (top / "plan" / "plan.json").write_text("{}\n")
    git(top, "init", "-q")
    git(top, "add", ".")
    git(top, "commit", "-q", "-m", "base")
    (tmp_path / "work").mkdir()
    runner, clock = Runner(), Clock()
    plan = str(top / "plan")
    work = str(tmp_path / "work")
    tools = RunTools(str(top / "plan" / "models-available.json"), str(TABLE), work, clock)
    return SimpleNamespace(plan_dir=plan, top=str(top), work=work, git=Git(str(top), runner),
                           models=Models(runner, clock, str(top)), clock=clock, tools=tools,
                           routing=Routing(plan, plan, str(TABLE), False, work, tools))


def run(ctx, monkeypatch, steps, asks):
    """planner_call of each ask at pair with the fake claude taking steps: the results and each call's arguments."""
    for k, v in fake_env(Path(ctx.top), steps).items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(ctx.top)
    found = [planner_call(ctx, ask, PAIR) for ask in asks]
    calls = Path(ctx.top).parent / "steps.json.calls"
    return found, [json.loads(x) for x in calls.read_text().splitlines()]


def option(argv, name):
    return argv[argv.index(name) + 1]


def test_stalled_draft_rerun_takes_a_new_session_id(ctx, monkeypatch):
    """A stalled draft's rerun starts a session with an id other than the stalled try's."""
    ask = {"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"], "step": "draft"}
    steps = [{"structured": {"plan": PLAN}, "exit": 7}, {"structured": {"plan": PLAN}}]
    [found], argvs = run(ctx, monkeypatch, steps, [ask])
    stalled, rerun = (option(a, "--session-id") for a in argvs)
    assert stalled != rerun and found["session_id"] == rerun and found["result"] == "accepted"
    runs = json.loads((Path(ctx.plan_dir) / "planning.json").read_text())["runs"]
    assert [(r["result"], r["session"]) for r in runs] == [("stalled", stalled), ("accepted", rerun)]


@pytest.mark.parametrize("kept, structured, result", [
    (True, {"item_answers": []}, "accepted"),   # the caller keeps the failed brief: the answers alone are enough
    (True, {"brief": {}}, "accepted"),
    (False, {"item_answers": []}, "error"),     # no brief kept: a retry has to return one
    (True, {}, "error"),
])
def test_brief_retry_may_return_the_answers_alone_only_with_a_kept_brief(ctx, monkeypatch, kept, structured, result):
    ask = {"layer": "brief", "phase": "01", "stage": "01.1", "inputs": ["- Layer: brief"], "step": "retry",
           "kept": kept}
    [found], _ = run(ctx, monkeypatch, [{"structured": structured}], [ask])
    assert found["result"] == result


def test_planning_call_may_not_read_the_plan_runs_or_the_work_folder(ctx, monkeypatch):
    ask = {"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"], "step": "draft"}
    _, [argv] = run(ctx, monkeypatch, [{"structured": {"plan": PLAN}}], [ask])
    denied = json.loads(option(argv, "--settings"))["permissions"]["deny"]
    folders = [(Path(ctx.work).absolute(), "[0-9]*"), (Path(ctx.plan_dir).absolute() / "runs", "*/*/[0-9]*")]
    named = [f"Read(/{folder}/{glob}/**)" for folder, glob in folders]
    real = [f"Read(/{folder.resolve()}/{glob}/**)" for folder, glob in folders]
    kept = Path(ctx.plan_dir).absolute() / "runs" / "sessions"
    sessions = [f"Read(/{kept}/**)", f"Read(/{kept.resolve()}/**)"]
    assert denied == list(dict.fromkeys([*named, *real, *sessions]))
    assert not any("claude-config" in rule or rule.endswith("/runs/**") for rule in denied)


CODEX = {**PAIR, "name": "gpt-6.2-sol medium", "tool": "codex", "model": "gpt-6.2-sol", "effort": "medium",
         "price_in": 2.0, "price_cached_in": 0.1, "price_out": 10.0, "split": {**PAIR["split"], "tool": "codex"}}


THREAD = "4bae852f-0855-43b9-96a3-b4eeb566ff5c"


def codex_call(ctx, monkeypatch, layer, answer, commands=(), act="", thread=THREAD, excerpt=""):
    """planner_call of layer's draft, given the excerpt heading, with a fake codex of the session thread that runs the
    shell line act, reports each (command, output) or (command, output, exit code) of commands as run, an exit code of
    None as never completed, and answers answer."""
    top = Path(ctx.top)
    ran_ = [{"id": f"c{n}", "type": "command_execution", "command": command, "aggregated_output": output,
             "exit_code": code[0] if code else 0} for n, (command, output, *code) in enumerate(commands)]
    said = {"id": "m", "type": "agent_message", "text": json.dumps(answer), "phase": "final_answer"}
    usage = {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1}
    events = [{"type": "thread.started", "thread_id": thread},
              *({"type": kind, "item": item} for item in ran_ for kind in ("item.started", "item.completed")
                if kind == "item.started" or item["exit_code"] is not None),
              {"type": "item.completed", "item": said}, {"type": "turn.completed", "usage": usage}]
    bin_dir = top.parent / "bin"
    bin_dir.mkdir(exist_ok=True)
    (top.parent / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    (bin_dir / "codex").write_text(f"#!/bin/sh\ncat >/dev/null\n{act}\ncat {shlex.quote(str(top.parent / 'events.jsonl'))}\n")
    (bin_dir / "codex").chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir), prepend=":")
    monkeypatch.setenv("CODEX_HOME", str(top.parent / "codex-home"))
    monkeypatch.setenv("CODEX_BUILD_SANDBOX", "workspace-write")
    inputs = [f"- Layer: {layer}", excerpt]
    return planner_call(ctx, {"layer": layer, "phase": None, "stage": None, "inputs": inputs, "step": "draft"}, CODEX)


def not_required(rule):
    """The names of the properties, at any depth of the schema rule, that their object does not require."""
    if isinstance(rule, list):
        return [name for item in rule for name in not_required(item)]
    if not isinstance(rule, dict):
        return []
    here = [name for name in rule.get("properties", {}) if name not in rule.get("required", [])]
    return here + not_required(list(rule.values()))


STAGE = {"id": "01.1", "brief": {"title": "t", "tests": [{"test": "t", "why_unit": None}]}}
FINDING = {"type": "issue", "when": "now", "phase": "01", "stage": None, "files": ["app/views.py"],
           "evidence": "evidence", "recommendation": "recommendation"}
ANSWERED = [  # layer, codex's answer with null for what it leaves out, the answer as accepted
    ("plan", {"plan": {"goal": "g", "outcomes": [{"id": "O1", "phase": None}], "docs": None}, "reader_answers": None,
              "finding_answers": None, "questions": None},
     {"plan": {"goal": "g", "outcomes": [{"id": "O1"}]}}),
    ("outline", {"phase": {"role": "r"}, "stages": [STAGE], "answers": None, "files_request": None,
                 "finding_answers": None, "questions": None},
     {"phase": {"role": "r"}, "stages": [{"id": "01.1", "brief": {"title": "t", "tests": [{"test": "t"}]}}]}),
    ("brief", {"brief": {"title": "t", "kind": None, "model_basis": None}, "item_answers": None, "questions": None},
     {"brief": {"title": "t"}}),
    ("architecture", {"findings": [FINDING], "verdicts": None}, {"findings": [FINDING]}),
    ("outline-review", {"findings": [FINDING], "verdicts": None}, {"findings": [FINDING]}),
]


@pytest.mark.parametrize("layer, given, accepted", ANSWERED, ids=[r[0] for r in ANSWERED])
def test_codex_answers_a_strict_schema_and_its_added_nulls_are_dropped(ctx, monkeypatch, layer, given, accepted):
    found = codex_call(ctx, monkeypatch, layer, given)
    assert not_required(json.loads((Path(found["folder"]) / "schema.json").read_text())) == []
    assert (found["result"], found["output"]) == ("accepted", accepted)


BROKEN = [  # case, what codex's shell does, its command, the command's output, the path the call is rejected for
    ("writes a file", "echo changed >> app/views.py", "true", "", "app/views.py"),
    ("names another call's file", "", "cat {other}", "", "{other}"),
    ("prints another call's file", "", "rg login {above}", "{other}:1:login\n", "{other}"),
]


@pytest.mark.parametrize("act, command, output, path", [r[1:] for r in BROKEN], ids=[r[0] for r in BROKEN])
def test_codex_planning_call_that_breaks_its_restrictions_is_rejected(ctx, monkeypatch, act, command, output, path):
    names = {"other": f"{ctx.work}/07-build/stream.jsonl", "above": str(Path(ctx.work).parent)}
    Path(names["other"]).parent.mkdir()
    Path(names["other"]).write_text("login\n")
    before = (Path(ctx.top) / "app" / "views.py").read_text()
    codex_call(ctx, monkeypatch, "architecture", {"findings": []},
               [(command.format(**names), output.format(**names))], act)
    [run_] = json.loads((Path(ctx.plan_dir) / "planning.json").read_text())["runs"]
    assert (run_["result"], run_["outside"]) == ("rejected", [path.format(**names)])
    assert (Path(ctx.top) / "app" / "views.py").read_text() == before


def reported_run(ctx, monkeypatch, command, output):
    """The result and outside of a codex planning call that reports command with output, the plan folder holding
    runs/sessions/x."""
    codex_call(ctx, monkeypatch, "architecture", {"findings": []}, [(command, output)])
    [run_] = json.loads((Path(ctx.plan_dir) / "planning.json").read_text())["runs"]
    return run_["result"], run_["outside"]


def kept_files(ctx, monkeypatch):
    """A kept session file, one with blanks, a sibling folder's file, a link to the sessions folder and a transcript;
    the names a command and its expected paths are formatted with."""
    top = Path(ctx.top)
    config = top.parent / "claude"
    monkeypatch.setattr(ctx.models, "config", str(config))
    transcript = config / "projects" / "repo" / "t.jsonl"
    for file in (top / "plan/runs/sessions/x", top / "plan/runs/sessions/a b", top / "plan/runs/sessions-old/x",
                 transcript):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("data\n")
    (top / "alias").symlink_to(top / "plan/runs/sessions")
    return {"top": ctx.top, "transcript": str(transcript)}


KEPT = "{top}/plan/runs/sessions/x"
READS = [  # case, command, its output, the path the call is rejected for, None when accepted
    ("plain", "cat plan/runs/sessions/x", "data\n", KEPT),
    ("quoted parts", "cat plan/runs/sess'ions'/x", "data\n", KEPT),
    ("quoted, unquoted and escaped parts", 'cat "plan"/ru\\ns/\'sessions\'/x', "data\n", KEPT),
    ("redirection", "cat <plan/runs/sessions/x", "data\n", KEPT),
    ("option value", "grep --file=plan/runs/sessions/x app/views.py", "data\n", KEPT),
    ("symlink", "cat alias/x", "data\n", "{top}/alias/x"),
    ("literal cd chain", "cd plan && cd runs && cat sessions/x", "data\n", KEPT),
    ("shell wrapper", "sh -c 'cat plan/runs/sessions/x'", "data\n", KEPT),
    ("recursive search", "rg data plan", "plan/runs/sessions/x:1:data\n", KEPT),
    ("transcript", "cat {transcript}", "data\n", "{transcript}"),
    ("path with blanks", "cat 'plan/runs/sessions/a b'", "data\n", "{top}/plan/runs/sessions/a b"),
    ("inline python", 'python3 -c "print(open(\'plan/runs/sessions/x\').read())"', "data\n", KEPT),
    ("sibling folder", "cat plan/runs/sessions-old/x", "data\n", None),
]


@pytest.mark.parametrize("command, output, path", [r[1:] for r in READS], ids=[r[0] for r in READS])
def test_codex_planning_call_that_reads_a_denied_path_is_rejected(ctx, monkeypatch, command, output, path):
    names = kept_files(ctx, monkeypatch)
    expected = ("accepted", []) if path is None else ("rejected", [path.format(**names)])
    assert reported_run(ctx, monkeypatch, command.format(**names), output) == expected


WILDCARDS = [  # case, command, its output, the path the call is rejected for, None when accepted
    ("single quoted", "printf '%s' 'plan/runs/*'", "plan/runs/*", None),
    ("double quoted", 'printf \'%s\' "plan/runs/*"', "plan/runs/*", None),
    ("escaped star", "printf '%s' plan/runs/\\*", "plan/runs/*", None),
    ("unquoted glob", "cat plan/runs/sess*/x", "data\n", KEPT),
    ("quoted literal file name", "cat 'plan/runs/sessions/x'", "data\n", KEPT),
    ("output beginning with the path", "cat app/views.py", "plan/runs/sessions/x:1:data\n", KEPT),
]


@pytest.mark.parametrize("command, output, path", [r[1:] for r in WILDCARDS], ids=[r[0] for r in WILDCARDS])
def test_codex_planning_call_with_a_wildcard_is_judged_by_its_quoting(ctx, monkeypatch, command, output, path):
    names = kept_files(ctx, monkeypatch)
    expected = ("accepted", []) if path is None else ("rejected", [path.format(**names)])
    assert reported_run(ctx, monkeypatch, command, output) == expected


NUMBERED = ("nl -ba app/views.py | sed -n '1,80p'", "     1\tdef login():\n     2\t    return render()\n")


@pytest.mark.parametrize("commands, result", [
    ([NUMBERED, ("rg render app/other.py", "1:def render():\n")], "accepted"),
    ([NUMBERED], "failed"),
])
def test_files_codex_commands_name_count_as_opened_by_a_revise(ctx, monkeypatch, commands, result):
    (Path(ctx.top) / "app" / "other.py").write_text("def render():\n    pass\n")
    given = {"plan": PLAN, "finding_answers": [{"id": "AR1", "answer": "disputed", "entries": [],
                                                "line": "app/views.py:1", "why": "w"}]}
    found = codex_call(ctx, monkeypatch, "plan", given, commands)
    now = [{"id": "AR1", "files": ["app/views.py", "app/other.py"]}]
    ctx.args = SimpleNamespace(spec=None, design=None)
    got = answered(ctx, {"layer": "plan", "phase": None, "now": now}, None, found, found)
    assert got["result"] == result


DISPUTED = {"plan": PLAN, "finding_answers": [{"id": "AR1", "answer": "disputed", "entries": [],
                                               "line": "app/views.py:1", "why": "w"}]}
OTHER_THREAD = "0b1f6f0e-3f7a-4d55-9c1e-2a9d8d6b7c11"
NUMBERED_X = "     1\tabc\n     2\tdef\n"
REVISES = [  # required file, command, output, exit code, lines shown beyond no excerpt and beyond line 1 (None: unread)
    ("x", "echo x", "x\n", 0, None),
    ("x", "cat [x]", "abc\ndef\n", 0, (2, 1)),
    ("x", "cat '[x]'", "", 0, None),
    ("x", "head -c 2 x", "ab", 0, (1, 0)),
    ("x", "tail -c 2 x", "f\n", 0, (1, 1)),
    ("é", "head -c 3 é", "é\n", 0, (1, 0)),
    ("a b", "cat 'a b'", "abc\ndef\n", 0, (2, 1)),
    ("x", "false && cat x", "", 1, None),
    ("x", "cat x", "cat: x: Permission denied\n", 1, None),
    ("x", "cat x", "", None, None),
    ("x", "wc x", "2 2 8 x\n", 0, None),
    ("x", "rg abc x", "abc\n", 0, (0, 0)),
    ("x", "nl -ba x | sed -n '1,80p'", NUMBERED_X, 0, (2, 1)),
]


def revise(ctx, monkeypatch, paths, command, **call):
    """The gated outcome and the beyond_pack of a revise of a finding listing paths whose fake codex ran command, a
    (command, output, exit code)."""
    found = codex_call(ctx, monkeypatch, "plan", DISPUTED, [command], **call)
    ctx.args = SimpleNamespace(spec=None, design=None)
    now = [{"id": "AR1", "files": paths}]
    got = answered(ctx, {"layer": "plan", "phase": None, "now": now}, None, found, found)
    return got, measures(ctx.top, found["folder"])["beyond_pack"]


@pytest.mark.parametrize("excerpted", [False, True], ids=["no-excerpt", "excerpt"])
@pytest.mark.parametrize("path, command, output, code, lines", REVISES)
def test_codex_revise_requires_supported_completed_reads(ctx, monkeypatch, excerpted, path, command, output, code,
                                                         lines):
    (Path(ctx.top) / path).write_text("é\né\n" if path == "é" else "abc\ndef\n")
    excerpt = f"### {path}:1-1" if excerpted else ""
    got, beyond = revise(ctx, monkeypatch, [path], (command, output, code), excerpt=excerpt)
    assert beyond == (lines[excerpted] if lines else 0)
    assert got["result"] == ("accepted" if lines else "failed")
    if lines:
        return
    [msg] = [p["msg"] for p in got["problems"]]
    hint = f"cat -- {shlex.quote(path)}"
    assert msg.startswith(f"AR1: the step did not open {path}; no supported completed read was found")
    assert f"`{hint}`" in msg
    retried, shown = revise(ctx, monkeypatch, [path], (hint, "abc\ndef\n", 0), excerpt=excerpt)
    assert (retried["result"], shown) == ("accepted", 1 if excerpted else 2)
    elsewhere, _ = revise(ctx, monkeypatch, [path], ("echo x", "x\n", 0), thread=OTHER_THREAD)
    assert elsewhere["result"] == "failed"
    resumed, _ = revise(ctx, monkeypatch, [path], ("echo x", "x\n", 0))
    assert resumed["result"] == "accepted"  # the retry's read is credited to a later try of its session
    if command == "echo x":
        quoted_retry(ctx, monkeypatch, ["a b", "it's"])


def quoted_retry(ctx, monkeypatch, paths):
    """A revise that read none of paths fails, and passes on running the command its message suggests."""
    for path in paths:
        (Path(ctx.top) / path).write_text("abc\ndef\n")
    got, _ = revise(ctx, monkeypatch, paths, ("echo x", "x\n", 0))
    [msg] = [p["msg"] for p in got["problems"]]
    hint = msg.split("`")[1]
    assert shlex.split(hint) == ["cat", "--", *paths]
    retried, _ = revise(ctx, monkeypatch, paths, (hint, "abc\ndef\n" * len(paths), 0))
    assert retried["result"] == "accepted"


def test_revise_preflight_rejects_denied_required_file(ctx, monkeypatch):
    top = Path(ctx.top)
    monkeypatch.setattr(ctx.models, "config", str(top / "claude"))
    for file in (top / "claude/projects/repo/t.jsonl", top / "plan/runs/sessions/x"):
        file.parent.mkdir(parents=True)
        file.write_text("data\n")
    (top / "alias").symlink_to(top / "plan/runs/sessions")
    steps = [{"structured": DISPUTED}]
    for key, value in fake_env(top, steps).items():
        monkeypatch.setenv(key, value)
    (top.parent / "bin" / "codex").write_text(f'#!/bin/sh\necho codex >> "{top.parent / "claude.log"}"\n')
    (top.parent / "bin" / "codex").chmod(0o755)
    for tool, pair in (("claude-code", PAIR), ("codex", CODEX)):
        for path, glob in (("claude/projects/repo/t.jsonl", "claude/projects/*/*.jsonl"),
                           ("alias/x", "plan/runs/sessions")):
            with pytest.raises(Halt) as halt:
                _step(ctx, {"layer": "plan", "phase": None, "now": [{"id": "AR1", "files": [path]}]}, pair)
            assert halt.value.reason == "build-error"
            assert halt.value.detail == (f"finding AR1 lists {path}, which the {tool} revise may not read: "
                                         f"it matches the denied path {top.resolve() / glob}")
    assert not (top.parent / "claude.log").exists() and not (top / "plan/planning.json").exists()
    [found], _ = run(ctx, monkeypatch, steps, [{"layer": "plan", "phase": None, "stage": None,
                                                "inputs": ["- Layer: plan"], "step": "draft"}])
    ctx.args = SimpleNamespace(spec=None, design=None)
    now = [{"id": "AR1", "files": ["app/views.py"]}]
    got = answered(ctx, {"layer": "plan", "phase": None, "now": now}, None, found, found)
    assert [p["msg"] for p in got["problems"]] == [
        ("AR1: the step did not open app/views.py; no supported completed read was found, so read each with the Read "
         "tool")]


def held(top):
    """Each file under top, git's own and planning.json left out, to its bytes; then the index."""
    found = {str(p.relative_to(top)): p.read_bytes() for p in top.rglob("*")
             if p.is_file() and ".git" not in p.parts and p.name != "planning.json"}
    return found, git(top, "ls-files", "-s")


def test_refused_planning_call_leaves_repository_and_plan_as_they_were(ctx, monkeypatch):
    top, folder = Path(ctx.top), Path(ctx.plan_dir)
    (folder / "01-x").mkdir()
    (folder / "01-x" / "01.1.json").write_text('{"brief": {}}\n')
    (folder / "spec.md").write_text("the spec\n")
    (top / "app" / "views.py").write_text("mine\n")
    before = held(top)
    charged = []
    monkeypatch.setattr(ctx.routing, "charge", lambda *a: charged.append(a))
    step = refused_for_usage(files={"plan/spec.md": "changed\n", "plan/plan.json": "{", "plan/added.md": "added\n",
                                    "app/views.py": "call\n"}, run=["rm plan/01-x/01.1.json"])
    ask = {"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"], "step": "draft"}
    [found], argvs = run(ctx, monkeypatch, [step], [ask])
    assert found["result"] == "moved" and len(argvs) == 1
    assert held(top) == before
    runs = json.loads((folder / "planning.json").read_text())["runs"]
    assert [r["result"] for r in runs] == ["moved"] and len(charged) == 1


LOCKED = ["echo call >> app/views.py", "echo new > app/new.py", "git add app/views.py app/new.py",
          "touch .git/index.lock"]
COMMITTED = ["echo { > plan/planning.json", "git add -A", "git commit -qm call"]


@pytest.mark.parametrize("commands", [LOCKED, COMMITTED], ids=["index-locked", "head-moved"])
def test_failed_restore_halts_the_planning_run(repo, commands):  # noqa: F811
    found = plan(repo, [{**LEVEL1, "run": commands}])
    output = found.stdout + found.stderr
    assert found.returncode == 10 and "build-error" in output
    assert len((repo.parent / "steps.json.calls").read_text().splitlines()) == 1
    if commands == LOCKED:
        [backup] = (repo / ".git").glob("pd-base-*")
        assert all(part in output for part in ("app/views.py", "app/new.py", str(backup.resolve())))
