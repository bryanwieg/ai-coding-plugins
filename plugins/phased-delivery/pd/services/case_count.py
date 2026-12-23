"""The counter of test cases that the build gate, the test step, the session hook and CI share."""

import os
import posixpath
import re
import shlex
import subprocess
import sys

from pd.effects.snapshots import extracted
from pd.effects.system import Git, Runner
from pd.measure.go_counts import counts

COMMAND = "PHASED_DELIVERY_PYTEST"
TIMEOUT = 60.0  # seconds one project's collection may take
# the files pytest takes its configuration from, each with the section that makes it one
CONFIGS = {"pytest.toml": "", ".pytest.toml": "", "pytest.ini": "", ".pytest.ini": "",
           "pyproject.toml": r"^\s*\[\s*tool\.pytest(\.ini_options)?\s*\]", "tox.ini": r"^\[pytest\]",
           "setup.cfg": r"^\[tool:pytest\]"}
# one id a line and a closing count, whatever the project's addopts and settings say; the project's folder is the root
COLLECT = ["--collect-only", "--verbosity=-1", "-o", "verbosity_test_cases=-1", "--color=no", "--capture=fd",
           "--disable-warnings", "--rootdir=.", "--confcutdir=."]
# the selector, `path::name` with any classes between, and the row id; a plugin's or doctest's name need not be an
# identifier, so a name part only has to start with a non-space and hold no bracket
TEST_ID = re.compile(r"((?=\S)(?:(?!::).)+(?:::(?=\S)(?:(?!::)[^\[\]])+)+)(?:\[(.*)\])?")


def count_cases(git: Git, rev: str) -> dict[str, list[str]]:
    """Qualified selector to the row ids pytest collects at rev, `""` for a test without rows. A selector is
    `path::name` for a top-level test or `path::Class::name` for a Python method, with further enclosing classes as
    needed; its path is repository-relative and it omits the parametrized row suffix. Raises RuntimeError on count
    failure."""
    try:
        paths = git.output("ls-tree", "-r", "-z", "--name-only", "--full-tree", rev).split("\0")
        return {**_go_cases(git, rev, paths), **_python_cases(git, rev, paths)}
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"counting the test cases of {rev}: {error}") from error


def _go_cases(git: Git, rev: str, paths: list[str]) -> dict[str, list[str]]:
    texts = {p: git.output("show", f"{rev}:{p}") for p in paths if p.endswith("_test.go")}
    found, failed = counts(texts)
    if failed:
        raise RuntimeError("\n".join(f"{path}: {reason}" for path, reason in failed.items()))
    cases = {}
    for path, counted in found.items():
        names = [n for n in counted["functions"] if n.startswith("Test") and "." not in n]
        cases.update({f"{path}::{name}": [""] for name in names})
    return cases


def _python_cases(git: Git, rev: str, paths: list[str]) -> dict[str, list[str]]:
    sources = [p for p in paths if p.endswith(".py")]
    if not sources:
        return {}
    command = _pytest_command()
    configured = {posixpath.dirname(p) for p in paths if _configures(git, rev, p)}
    projects = {_project(p, configured) for p in sources}
    cases = {}
    with extracted(git, rev) as top:
        for root in sorted(projects):
            found = _collected(git.runner, os.path.join(top, root), [*command, *COLLECT, *_bounds(root, configured)])
            cases.update({posixpath.join(root, selector): rows for selector, rows in found.items()})
    return cases


def _pytest_command() -> list[str]:
    try:
        words = shlex.split(os.environ.get(COMMAND, ""))
    except ValueError as error:
        raise RuntimeError(f"{COMMAND}: {error}") from error
    if not words:
        return [sys.executable, "-m", "pytest"]
    if os.path.dirname(words[0]) and not os.path.isabs(words[0]):
        raise RuntimeError(f"{COMMAND}: {words[0]} is neither an absolute path nor a name on PATH")
    return words


def _configures(git: Git, rev: str, path: str) -> bool:
    section = CONFIGS.get(posixpath.basename(path))
    return section is not None and re.search(section, git.output("show", f"{rev}:{path}"), re.MULTILINE) is not None


def _under(path: str, folder: str) -> bool:
    return not folder or path.startswith(f"{folder}/")


def _project(path: str, configured: set[str]) -> str:
    """The innermost configured folder holding path, else the repository root."""
    return max((r for r in configured | {""} if _under(path, r)), key=len)


def _bounds(root: str, configured: set[str]) -> list[str]:
    """The options that keep the collection of root out of the configured folders below it and, when root has no
    configuration, keep pytest from taking one from the folders above the snapshot."""
    below = [f"--ignore={posixpath.relpath(r, root or '.')}" for r in sorted(configured - {root}) if _under(r, root)]
    return below if root in configured else [*below, "-c", os.devnull]


def _collected(runner: Runner, folder: str, command: list[str]) -> dict[str, list[str]]:
    """The row ids by selector, relative to folder, that command's collection there prints."""
    run = runner.run(command, folder, timeout=TIMEOUT)
    if run.code not in (0, 5):  # 5: no tests
        raise RuntimeError(f"pytest's collection ended with status {run.code}:\n{(run.out + run.err).strip()}")
    ids = [TEST_ID.fullmatch(line) for line in run.out.split("\n") if "::" in line]
    said = re.findall(r"^(?:no|(\d+)(?:/\d+)?) tests? collected", run.out, re.MULTILINE)
    if said != [str(len(ids) or "")] or not all(ids):
        raise RuntimeError(f"pytest's output does not read as a collection:\n{(run.out + run.err).strip()}")
    cases: dict[str, list[str]] = {}
    for selector, row in (found.groups("") for found in ids):
        cases.setdefault(selector, []).append(row)
    return cases
