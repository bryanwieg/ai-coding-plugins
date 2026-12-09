"""Deleting and sweeping claude session files against a temporary CLAUDE_CONFIG_DIR."""

import json

from pd.effects.sessions import delete_session, sweep_sessions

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
