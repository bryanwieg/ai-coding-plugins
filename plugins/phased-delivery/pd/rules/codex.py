"""Why Codex can be unavailable, and the command or step that fixes each reason, in the form of the driver's NEXT."""

CODEX_UNAVAILABLE = {
    "off": "unset AI_CODEX",
    "not-installed": "npm i -g @openai/codex",
    "signed-out": "codex login --device-auth",
    "cannot-run": "codex logout && codex login --device-auth",
    "model-refused": "remove the model from the codex entry of models-available.json, then rerun select-models.py",
    "exhausted": "wait for the reset",
    "at-limit": "wait for the reset",
    "sandbox": "CODEX_BUILD_SANDBOX=danger-full-access",
    "no-row": "none",
}
