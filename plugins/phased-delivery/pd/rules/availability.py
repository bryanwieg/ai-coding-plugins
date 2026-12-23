"""Each tool's unavailable reasons, their fixes and when they expire."""

from typing import Literal, NamedTuple


class Out(NamedTuple):
    fix: str
    ends: Literal["reset", "delay", "reading", "run"]


_SHARED = {
    "exhausted": Out("wait for the reset", "reset"),
    "at-limit": Out("wait for the reset", "reset"),
    "no-row": Out("correct the tool's entry in models-available.json, then rerun select-models.py", "reading"),
    "stalled": Out("read the call's stall.md", "delay"),
}
_MODEL_FIX = "remove the model from the {} entry of models-available.json, then rerun select-models.py"

UNAVAILABLE: dict[str, dict[str, Out]] = {
    "claude-code": {
        "off": Out("unset AI_CLAUDE", "reading"),
        "not-installed": Out("npm i -g @anthropic-ai/claude-code", "reading"),
        "signed-out": Out("claude auth login", "reading"),
        "cannot-run": Out("claude auth logout && claude auth login", "delay"),
        "model-refused": Out(_MODEL_FIX.format("claude-code"), "run"),
        **_SHARED,
    },
    "codex": {
        "off": Out("unset AI_CODEX", "reading"),
        "not-installed": Out("npm i -g @openai/codex", "reading"),
        "signed-out": Out("codex login --device-auth", "reading"),
        "cannot-run": Out("codex logout && codex login --device-auth", "delay"),
        **_SHARED,
        "model-refused": Out(_MODEL_FIX.format("codex"), "run"),
        "sandbox": Out("CODEX_BUILD_SANDBOX=danger-full-access", "run"),
    },
}
