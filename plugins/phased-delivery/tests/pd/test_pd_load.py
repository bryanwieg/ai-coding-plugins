"""pd's load (pd.rules.load and pd.services.load) against today's scripts/load.py, on the briefs of the fixture
plan and of the real plans found in the repository, at a base on a temporary repository."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess

import pytest

from pd.effects.system import Git, Runner
from pd.rules import load as rules
from pd.services import load as service

PLUGIN = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures" / "plan"
# the real plans are local working folders; the test uses those present
REAL = PLUGIN.parents[1] / ".ai-scratchpad"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def old_load():
    spec = importlib.util.spec_from_file_location("load", PLUGIN / "scripts" / "load.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def briefs():
    paths = sorted(FIXTURE.glob("*/[0-9][0-9].*.json")) + sorted(REAL.glob("**/[0-9][0-9].[0-9]*.json"))
    found = [json.loads(p.read_text()).get("brief") for p in paths if "runs" not in p.parts]
    return [b for b in found if isinstance(b, dict) and "files" in b]


def repository(root, briefs):
    """A repository holding the briefs' edited files, some with a test file, so every dimension varies."""
    paths = sorted({f["path"] for b in briefs for f in b["files"] if f["action"] != "create"})
    for i, path in enumerate(paths):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("line\n" * (len(path) % 7 + 1))
        if i % 3 == 0:
            (root / "tests").mkdir(exist_ok=True)
            (root / "tests" / f"test_{rules.module_of(path)}.py").write_text(f"# {os.path.basename(path)}\n")
    env = {**os.environ, **GIT_ENV}
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-q", "--allow-empty", "-m", "base"]):
        subprocess.run(["git", "-C", str(root), *cmd], env=env, check=True, capture_output=True)
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


def test_load_matches(tmp_path):
    old, given = old_load(), briefs()
    base = repository(tmp_path, given)
    git = Git(str(tmp_path), Runner())
    assert given
    for brief in given:
        try:
            expected = old.dimensions(brief, str(tmp_path), base)
        except (KeyError, TypeError) as e:  # a brief of a format neither reads
            with pytest.raises(type(e)):
                service.dimensions(brief, git, base)
            continue
        dims = service.dimensions(brief, git, base)
        # pd counts only the brief's own substantive files' modules, the old script every file's and its cited
        # files' too; pd holds no deleted file in context
        deleted = sum(len((tmp_path / f["path"]).read_text().splitlines()) for f in brief["files"]
                      if f["action"] == "delete")
        assert dims["context_lines"] == expected["context_lines"] - deleted, brief["title"]
        assert without(dims) == without(expected), brief["title"]
        assert dims["span"] - dims["modules"] == expected["span"] - expected["modules"], brief["title"]
        assert dims["modules"] <= expected["modules"], brief["title"]
        for tokens in (None, 25000):
            assert rules.needs(expected, tokens) == old.needs(expected, tokens)
            assert rules.needs_arg(rules.needs(expected, tokens)) == old.needs_arg(old.needs(expected, tokens))


def without(dims):
    return {k: v for k, v in dims.items() if k not in ("modules", "span", "context_lines")}


def test_modules_count_substantive_files():
    def brief(*files):
        return {"files": [{"path": p, "action": a, "lines": n} for p, a, n in files]}
    # a rename across many files, or deletions with one-line caller fixes, asks little comprehension
    assert rules.modules(brief(*[(f"app/m{i}.py", "edit", "under 30") for i in range(6)])) == set()
    assert rules.modules(brief(("app/old.py", "delete", "over 150"), ("app/user.py", "edit", "under 30"),
                               ("tests/test_old.py", "delete", "over 150"))) == set()
    assert rules.modules(brief(("app/new.py", "create", "under 30"), ("app/core.py", "edit", "30-150"),
                               ("app/big.py", "edit", "over 150"), ("tests/test_core.py", "edit", "30-150"),
                               ("README.md", "edit", "over 150"))) == {"app/new", "app/core", "app/big"}
