import json
import os
from pathlib import Path
import subprocess
import time

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SCRIPT = SCRIPTS / "claude-build.sh"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

USAGE = {"input_tokens": 100, "output_tokens": 5, "cache_read_input_tokens": 1000,
         "cache_creation_input_tokens": 20}
BUILT = {"type": "result", "subtype": "success", "result": "Built it.", "usage": USAGE,
         "total_cost_usd": 0.1234}
# A real budget stop (2026-11-23) reports zero usage and the counts under modelUsage.
CAPPED = {"type": "result", "subtype": "error_max_budget_usd", "total_cost_usd": 0.5,
          "usage": {k: 0 for k in USAGE},
          "modelUsage": {"claude-haiku-5-5": {"inputTokens": 2, "outputTokens": 188,
                                              "cacheReadInputTokens": 12427,
                                              "cacheCreationInputTokens": 9070}}}


def run(tmp_path, events, code=0, permissions=None, pause=0, stall=None, thinking=True, child=False,
        guide=(), prompt=None):
    """Run the script with a stub `claude` that records its arguments and prints EVENTS.

    THINKING: whether the stub knows --thinking-display (claude-build.sh probes it first).
    CHILD: the stub leaves a process running, its pid in child.pid.
    GUIDE: the optional seventh argument. PROMPT: the prompt file, by default prompt.md written here."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "events.jsonl").write_text("not json\n" + "".join(json.dumps(e) + "\n" for e in events))
    (tmp_path / "prompt.md").write_text("Build stage 03.1.")
    stub = bin_dir / "claude"
    probe = ("echo \"error: option '--thinking-display <display>' argument 'check' is invalid\" >&2; exit 1"
             if thinking else "echo 2.1.330; exit 0")
    stub.write_text(f'#!/bin/sh\ncase " $* " in *" --version "*) {probe};; esac\n'
                    f'printf "%s\\n" "$@" > "{tmp_path / "args.txt"}"\n'
                    f'cat > "{tmp_path / "stdin.txt"}"\n'
                    + (f'sleep 300 > /dev/null 2>&1 & echo $! > "{tmp_path / "child.pid"}"\n' if child else "")
                    + f'echo "claude failed" >&2\ncat "{tmp_path / "events.jsonl"}"\nsleep {pause}\nexit {code}\n')
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    # a test HOME, so --settings does not depend on this machine's plugins
    env["HOME"] = str(tmp_path / "home")
    for name in ("CLAUDE_BUILD_PERMISSIONS", "CLAUDE_CONFIG_DIR", "CLAUDE_BUILD_PLUGINS"):
        env.pop(name, None)
    if permissions:
        env["CLAUDE_BUILD_PERMISSIONS"] = permissions
    if stall:
        env["CLAUDE_BUILD_STALL"] = stall
    return subprocess.run(
        ["sh", SCRIPT, str(tmp_path), prompt or str(tmp_path / "prompt.md"), "opus", "high", "2.5", str(tmp_path / "out"), *guide],
        env=env, capture_output=True, text=True,
    )


@pytest.mark.parametrize(
    "events, status, code, message",
    [
        ([{"type": "system"}, BUILT], 0, 0, "Tokens: 1125\nCost: 0.12"),
        ([CAPPED], 1, 8, "Tokens: 21687"),
        ([{"type": "system"}], 0, 1, "claude failed"),
        ([], 3, 3, "Tokens: unknown\nCost: unknown"),
        # an error result is never "built", even when claude exits 0
        ([{**BUILT, "subtype": "error_during_execution", "is_error": True}], 0, 1, "error result"),
    ],
)
def test_outcomes(tmp_path, events, status, code, message):
    result = run(tmp_path, events, status)
    assert result.returncode == code
    assert message in result.stdout + result.stderr
    args = (tmp_path / "args.txt").read_text().splitlines()
    # the prompt goes on stdin, not as an argument
    assert args[:2] == ["-p", "--model"] and (tmp_path / "stdin.txt").read_text() == "Build stage 03.1."
    for flag, value in [("--model", "opus"), ("--effort", "high"), ("--max-budget-usd", "2.5"),
                        ("--permission-mode", "acceptEdits"), ("--output-format", "stream-json"),
                        # no installed_plugins.json under the test HOME: phased-delivery off only
                        ("--settings", '{"enabledPlugins": {"phased-delivery@ai-coding-plugins": false}}'),
                        ("--thinking-display", "summarized"),
                        # only the tools builders use; no MCP servers, skills or slash commands
                        ("--tools", "Bash,Read,Edit,Write,LSP")]:
        assert args[args.index(flag) + 1] == value
    assert {"--no-session-persistence", "--include-partial-messages", "--forward-subagent-text",
            "--strict-mcp-config", "--disable-slash-commands"} <= set(args)
    assert "--mcp-config" not in args
    if events and events[-1] is BUILT:
        assert (tmp_path / "out" / "report.md").read_text() == "Built it."


def test_guide_in_system_prompt(tmp_path):
    guide = tmp_path / "guide.md"
    guide.write_text("Stage builder directions.")
    assert run(tmp_path, [BUILT], guide=[str(guide)]).returncode == 0
    args = (tmp_path / "args.txt").read_text().splitlines()
    assert args[args.index("--append-system-prompt-file") + 1] == str(guide)
    assert "--exclude-dynamic-system-prompt-sections" in args
    assert args[:2] == ["-p", "--model"] and (tmp_path / "stdin.txt").read_text() == "Build stage 03.1."
    assert not any("Stage builder directions." in arg for arg in args)

    # six arguments: no guide to append, and the cache flag is passed all the same
    plain = tmp_path / "plain"
    plain.mkdir()
    assert run(plain, [BUILT]).returncode == 0
    args = (plain / "args.txt").read_text().splitlines()
    assert "--append-system-prompt-file" not in args
    assert "--exclude-dynamic-system-prompt-sections" in args


def test_prompt_over_the_argument_limit(tmp_path):
    # one command-line argument holds at most 128 KB; the prompt goes on stdin, so its size does not matter
    big = "x" * 300_000
    (tmp_path / "big.md").write_text(big)
    result = run(tmp_path, [BUILT], prompt=str(tmp_path / "big.md"))
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "stdin.txt").read_text() == big


def test_usage_lists_exit_codes():
    result = subprocess.run(["sh", SCRIPT], capture_output=True, text=True)
    assert result.returncode == 2
    assert "# Exit: 0 built" in result.stderr and "# 10 stalled" in result.stderr
    assert result.stderr.rstrip().endswith("the orchestrator does.")


def test_permissions_setting(tmp_path):
    result = run(tmp_path, [BUILT], permissions="bypassPermissions")
    args = (tmp_path / "args.txt").read_text().splitlines()
    assert result.returncode == 0 and args[args.index("--permission-mode") + 1] == "bypassPermissions"
    other = tmp_path / "other"
    other.mkdir()
    assert run(other, [BUILT], permissions="default").returncode == 2
    assert not (other / "args.txt").exists()  # refused before running claude


def test_stall_stops_the_call(tmp_path):
    result = run(tmp_path, [{"type": "system"}], pause=30, stall="0.5")
    assert result.returncode == 7
    assert "Tokens: unknown" in result.stdout and "stalled" in result.stderr
    other = tmp_path / "other"
    other.mkdir()
    assert run(other, [BUILT], stall="soon").returncode == 2


@pytest.mark.parametrize("pause, stall, code", [(30, "0.5", 7), (0, None, 0)])
def test_processes_left_by_the_call_are_stopped(tmp_path, pause, stall, code):
    # stalled or finished, nothing the call started outlives it
    assert run(tmp_path, [BUILT], pause=pause, stall=stall, child=True).returncode == code
    pid = int((tmp_path / "child.pid").read_text())
    time.sleep(0.3)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_thinking_display_left_out_when_unknown(tmp_path):
    # a claude without the undocumented option would fail the call on it
    assert run(tmp_path, [BUILT], thinking=False).returncode == 0
    assert "--thinking-display" not in (tmp_path / "args.txt").read_text().splitlines()


def test_builders_get_plugin_allowlist(tmp_path):
    home = tmp_path / "home"
    config = home / ".claude" / "plugins"
    config.mkdir(parents=True)
    (config / "installed_plugins.json").write_text(
        (FIXTURES / "installed_plugins.json").read_text().replace("{home}", str(home)))
    installs = json.loads((config / "installed_plugins.json").read_text())["plugins"]
    for key, [install] in installs.items():
        manifest = Path(install["installPath"]) / ".claude-plugin" / "plugin.json"
        manifest.parent.mkdir(parents=True)
        lsp = {"lspServers": {"pyright": {"command": "pyright-langserver"}}} if key.startswith("pyright") else {}
        manifest.write_text(json.dumps({"name": key.split("@")[0], **lsp}))
    # gopls-lsp declares its server only in the marketplace entry
    listing = config / "marketplaces" / "claude-plugins-official" / ".claude-plugin" / "marketplace.json"
    listing.parent.mkdir(parents=True)
    listing.write_text(json.dumps({"plugins": [{"name": "gopls-lsp", "lspServers": {"gopls": {"command": "gopls"}}}]}))
    (home / ".claude" / "settings.json").write_text(json.dumps({"enabledPlugins": {k: True for k in installs}}))

    assert run(tmp_path, [BUILT]).returncode == 0
    args = (tmp_path / "args.txt").read_text().splitlines()
    assert json.loads(args[args.index("--settings") + 1]) == {"enabledPlugins": {
        "ponytail@ponytail": False, "phased-delivery@ai-coding-plugins": False,
        "pyright-lsp@claude-plugins-official": True, "gopls-lsp@claude-plugins-official": True}}

    # CLAUDE_BUILD_PLUGINS keeps a plugin on, never phased-delivery; CLAUDE_CONFIG_DIR replaces ~/.claude
    env = {**os.environ, "HOME": str(tmp_path / "elsewhere"), "CLAUDE_CONFIG_DIR": str(home / ".claude"),
           "CLAUDE_BUILD_PLUGINS": "ponytail@ponytail, phased-delivery@ai-coding-plugins"}
    listed = subprocess.run(["python3", SCRIPTS / "claude-stream.py", "settings"],
                            env=env, capture_output=True, text=True, check=True)
    plugins = json.loads(listed.stdout)["enabledPlugins"]
    assert plugins["ponytail@ponytail"] is True and plugins["phased-delivery@ai-coding-plugins"] is False

    # no installed_plugins.json under HOME: phased-delivery off only, and one warning on stderr
    missing = tmp_path / "missing"
    missing.mkdir()
    fallback = run(missing, [BUILT])
    assert fallback.returncode == 0
    fallback_args = (missing / "args.txt").read_text().splitlines()
    assert json.loads(fallback_args[fallback_args.index("--settings") + 1]) == {
        "enabledPlugins": {"phased-delivery@ai-coding-plugins": False}}
    warnings = [line for line in fallback.stderr.splitlines() if line.startswith("claude-stream.py:")]
    assert len(warnings) == 1 and "only phased-delivery is off" in warnings[0]
