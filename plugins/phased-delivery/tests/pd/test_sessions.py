"""Deleting and sweeping claude session files against a temporary CLAUDE_CONFIG_DIR."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from pd.effects.fakes import FakeClock
from pd.effects.sessions import delete_session, sweep_sessions
from pd.rules.driver import Action
from pd.services import run_phase, run_plan
from test_run_phase_service import make_ctx, stage

ONE = "4bae852f-0855-43b9-96a3-b4eeb566ff5c"
TWO = "9c1d2e3f-0000-4000-8000-0123456789ab"
THREE = "0f1e2d3c-1111-4222-8333-444455556666"
REPO = "/work/repo"


def project(tmp_path, monkeypatch, slug="-work-repo"):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    folder = tmp_path / "config" / "projects" / slug
    folder.mkdir(parents=True)
    return folder


def session(folder, sid):
    (folder / f"{sid}.jsonl").write_text("{}\n")
    (folder / sid).mkdir()
    (folder / sid / "note.txt").write_text("x")


def test_delete_removes_file_and_folder(tmp_path, monkeypatch):
    folder = project(tmp_path, monkeypatch)
    session(folder, ONE)
    session(folder, TWO)
    assert delete_session(REPO, ONE) == [str(folder / f"{ONE}.jsonl"), str(folder / ONE)]
    assert sorted(p.name for p in folder.iterdir()) == [TWO, f"{TWO}.jsonl"]


def test_delete_removes_symlink_not_target(tmp_path, monkeypatch):
    folder = project(tmp_path, monkeypatch)
    target = tmp_path / "target"
    target.mkdir()
    (target / "keep.txt").write_text("x")
    (folder / ONE).symlink_to(target)
    assert delete_session(REPO, ONE) == [str(folder / ONE)]
    assert not (folder / ONE).exists() and (target / "keep.txt").read_text() == "x"


def test_slug_replaces_non_alphanumerics(tmp_path, monkeypatch):
    folder = project(tmp_path, monkeypatch, "-home-a-b-my-repo-v2-x")
    session(folder, ONE)
    assert delete_session("/home/a.b/my_repo v2.x", ONE) == [str(folder / f"{ONE}.jsonl"), str(folder / ONE)]
    assert list(folder.iterdir()) == []


def test_delete_refuses_non_uuid_id(tmp_path, monkeypatch, capsys):
    folder = project(tmp_path, monkeypatch)
    session(folder, ONE)
    outside = tmp_path / "config" / "keep.txt"
    outside.write_text("x")
    for sid in ("../..", "a/b", "", ONE + "x", ONE + "\n"):
        assert delete_session(REPO, sid) == []
        assert "not in UUID form" in capsys.readouterr().err
    assert outside.exists() and (folder / ONE / "note.txt").exists() and (folder / f"{ONE}.jsonl").exists()


def test_delete_missing_files_is_quiet(tmp_path, monkeypatch, capsys):
    project(tmp_path, monkeypatch)
    assert delete_session(REPO, ONE) == []
    assert capsys.readouterr().err == ""


def record(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if isinstance(text, str) else json.dumps(text))


def test_sweep_deletes_recorded_sessions(tmp_path, monkeypatch):
    folder = project(tmp_path, monkeypatch)
    session(folder, ONE)
    (folder / f"{TWO}.jsonl").write_text("{}\n")
    runs = tmp_path / "runs"
    record(runs / "a" / "01-build" / "session.json", {"id": ONE, "steps": 1})
    record(runs / "a" / "02-fix" / "deep" / "session.json", {"id": ONE, "steps": 2})
    record(runs / "b" / "session.json", {"id": TWO})
    record(runs / "c" / "x" / "y" / "session.json", {"id": THREE})
    assert sweep_sessions(str(runs), REPO) == [ONE, TWO]
    assert list(folder.iterdir()) == []
    assert sweep_sessions(str(tmp_path / "missing"), REPO) == []


def test_sweep_skips_bad_session_json(tmp_path, monkeypatch, capsys):
    folder = project(tmp_path, monkeypatch)
    session(folder, ONE)
    outside = tmp_path / "config" / "keep.txt"
    outside.write_text("x")
    runs = tmp_path / "runs"
    record(runs / "malformed" / "session.json", "{not json")
    record(runs / "list" / "session.json", [ONE])
    record(runs / "no-id" / "session.json", {"steps": 1})
    record(runs / "null-id" / "session.json", {"id": None})
    record(runs / "int-id" / "session.json", {"id": 7})
    record(runs / "unsafe" / "session.json", {"id": "../.."})
    (runs / "binary").mkdir()
    (runs / "binary" / "session.json").write_bytes(b"\xff\xfe")
    assert sweep_sessions(str(runs), REPO) == []
    assert "not in UUID form" in capsys.readouterr().err
    assert outside.exists() and (folder / ONE / "note.txt").exists() and (folder / f"{ONE}.jsonl").exists()


def plan_ctx(tmp_path):
    plan_dir = tmp_path / "plan"
    plan_dir.mkdir()
    work = tmp_path / "work"  # outside runs/
    work.mkdir()
    return SimpleNamespace(plan_dir=str(plan_dir), top="/work/repo", work=str(work), args=SimpleNamespace(size=None),
                           settings={}, clock=FakeClock(datetime(2026, 12, 9, tzinfo=UTC).timestamp()))


def phase_ctx(tmp_path, monkeypatch):
    two = stage("Two", "after 01.1", "src/two.txt", "true")
    ctx, top, _, _ = make_ctx(tmp_path, monkeypatch, [], two, [])
    ctx.work = str(tmp_path / "work")  # outside runs/
    (tmp_path / "work").mkdir()
    return ctx


def drive(monkeypatch, tmp_path, kind, end):
    """The ctx and the first-step fake of the driver kind ("plan" or "phase"): the session files recorded under
    runs/ and under a work folder outside it exist, the fake step checks that the start sweep deleted them,
    records THREE in the work folder, then ends as end says: "halt" or "raise"."""
    ctx = plan_ctx(tmp_path) if kind == "plan" else phase_ctx(tmp_path, monkeypatch)
    folder = project(tmp_path, monkeypatch, re.sub(r"[^A-Za-z0-9]", "-", ctx.top))
    session(folder, ONE)
    record(Path(ctx.plan_dir) / "runs" / "earlier" / "session.json", {"id": ONE})
    session(folder, TWO)
    record(tmp_path / "work" / "old" / "session.json", {"id": TWO})
    cwd = tmp_path / "elsewhere"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    halt = {"step": "plan" if kind == "plan" else "prepare", "reason": "r", "detail": "d", "next": "n",
            "layer": "plan", "phase": None, "stage": None}

    def step(_state):
        assert list(folder.iterdir()) == []  # before the first step
        session(folder, THREE)
        record(tmp_path / "work" / "new" / "session.json", {"id": THREE})
        if end == "raise":
            raise RuntimeError("step failed")
        return Action("halt", None if kind == "plan" else "01.1", halt)

    monkeypatch.setattr(run_plan if kind == "plan" else run_phase,
                        "next_plan_action" if kind == "plan" else "next_action", step)
    return ctx, folder


def test_run_plan_sweeps_at_start_and_halted_exit(tmp_path, monkeypatch):
    ctx, folder = drive(monkeypatch, tmp_path, "plan", "halt")
    assert run_plan.run(ctx) == 10
    assert list(folder.iterdir()) == []


def test_run_phase_sweeps_at_start_and_halted_exit(tmp_path, monkeypatch):
    ctx, folder = drive(monkeypatch, tmp_path, "phase", "halt")
    assert run_phase.run(ctx) == 10
    assert list(folder.iterdir()) == []


@pytest.mark.parametrize("kind", ["plan", "phase"])
def test_drivers_sweep_when_the_loop_raises(tmp_path, monkeypatch, kind):
    ctx, folder = drive(monkeypatch, tmp_path, kind, "raise")
    with pytest.raises(RuntimeError, match="step failed"):
        (run_plan if kind == "plan" else run_phase).run(ctx)
    assert list(folder.iterdir()) == []
