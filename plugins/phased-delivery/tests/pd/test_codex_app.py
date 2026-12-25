from pd.cli import plan_mode


def test_sketch_warns_of_hooks_codex_skips(tmp_path, monkeypatch, capsys):
    sketch = tmp_path / "sketch.json"
    sketch.write_text("{}")
    monkeypatch.setenv("CODEX_THREAD_ID", "t")

    def warned(hooks):
        result = {"data": [{"hooks": [{"pluginId": "phased-delivery@m", **h} for h in hooks]}]}
        monkeypatch.setattr("pd.effects.codex_app.app_server_answer", lambda method, params: result)
        plan_mode.main(["sketch", str(sketch)])
        return capsys.readouterr().err

    trusted = {"eventName": "stop", "enabled": True, "trustStatus": "trusted"}
    changed = {"eventName": "postToolUse", "enabled": True, "trustStatus": "modified"}
    assert warned([trusted]) == ""
    assert "skips 1 of the 2 phased-delivery hooks (postToolUse)" in warned([trusted, changed])
    assert "skips 1 of the 1" in warned([{**trusted, "enabled": False}])
    assert "has no phased-delivery hooks" in warned([])
    monkeypatch.setattr("pd.effects.codex_app.app_server_answer", lambda method, params: None)
    plan_mode.main(["sketch", str(sketch)])
    assert "could not check" in capsys.readouterr().err
