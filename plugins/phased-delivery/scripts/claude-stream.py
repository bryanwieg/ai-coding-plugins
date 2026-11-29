#!/usr/bin/env python3
"""Claude call helpers for claude-build.sh.

Usage: claude-stream.py settings

settings: prints the builders' --settings JSON, {"enabledPlugins": {...}}.
Every installed plugin is off except language-server plugins (lspServers in
their plugin.json or marketplace entry) and those named in
CLAUDE_BUILD_PLUGINS (comma- or space-separated name@marketplace), which
keep the value the user's settings.json gives them (left out when it gives
none). phased-delivery is always off. Reads installed_plugins.json and
settings.json under $CLAUDE_CONFIG_DIR or ~/.claude; when either cannot be read
or used, turns off phased-delivery only and warns on stderr.
Exits 0, or 2 for any other arguments.
"""

import json
import os
from pathlib import Path
import sys


OWN = "phased-delivery@ai-coding-plugins"


def read_json(path):
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def is_lsp(config, key, installs):
    name, _, marketplace = key.partition("@")
    manifests = [read_json(Path(i.get("installPath", "")) / ".claude-plugin" / "plugin.json")
                 for i in installs if isinstance(i, dict)]
    listing = read_json(config / "plugins" / "marketplaces" / marketplace / ".claude-plugin" / "marketplace.json")
    entries = [p for p in listing.get("plugins", []) if isinstance(p, dict) and p.get("name") == name]
    return any("lspServers" in m for m in manifests + entries)


def settings():
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    listed = os.environ.get("CLAUDE_BUILD_PLUGINS", "").replace(",", " ").split()
    try:
        installed = dict(json.loads((config / "plugins" / "installed_plugins.json").read_text())["plugins"])
        user = read_json(config / "settings.json").get("enabledPlugins") or {}
        kept = {k for k in installed if k in listed or is_lsp(config, k, installed[k] or [])} - {OWN}
        plugins = {k: (user[k] if k in kept else False) for k in installed if k not in kept or k in user}
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"claude-stream.py: cannot read the plugin list or settings ({error}); only phased-delivery is off",
              file=sys.stderr)
        return {"enabledPlugins": {OWN: False}}
    return {"enabledPlugins": {**plugins, OWN: False}}


if __name__ == "__main__":
    if sys.argv[1:] != ["settings"]:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    print(json.dumps(settings()))
