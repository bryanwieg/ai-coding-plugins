from pd.cli import plan_mode


def test_sketch_warns_of_hooks_codex_skips(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("shutil.which", lambda name: name)
    sketch = tmp_path / "sketch.json"
    sketch.write_text("{}")
    monkeypatch.setenv("CODEX_THREAD_ID", "t")

    def warned(hooks):
        result = {"data": [{"hooks": [{"pluginId": "phased-delivery@m", **h} for h in hooks]}]}
        monkeypatch.setattr("pd.effects.codex_app.app_server_answer", lambda method, params, **_: result)
        plan_mode.main(["sketch", str(sketch)])
        return capsys.readouterr().err

    trusted = {"eventName": "stop", "enabled": True, "trustStatus": "trusted"}
    changed = {"eventName": "postToolUse", "enabled": True, "trustStatus": "modified"}
    assert warned([trusted]) == ""
    assert "separate Codex app server: postToolUse trust=modified" in warned([trusted, changed])
    assert "stop disabled" in warned([{**trusted, "enabled": False}])
    assert "no phased-delivery hooks listed" in warned([])
    monkeypatch.setattr("pd.effects.codex_app.app_server_answer", lambda method, params, **_: None)
    plan_mode.main(["sketch", str(sketch)])
    assert "could not check" in capsys.readouterr().err
    monkeypatch.setattr("shutil.which", lambda name: None)
    plan_mode.main(["sketch", str(sketch)])
    assert "codex executable not found on PATH" in capsys.readouterr().err
