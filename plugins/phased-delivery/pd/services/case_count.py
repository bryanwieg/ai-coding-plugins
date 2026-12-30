import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from pd.effects.shell import executable_index, parse_commands
from pd.effects.snapshots import extracted
from pd.effects.system import Completed, Git, Runner
from pd.measure.go_counts import counts

COMMAND = "PHASED_DELIVERY_PYTEST"
TIMEOUT = 60.0  # seconds one project's collection may take
# the files pytest takes its configuration from, each with the section that makes it one
CONFIGS = {"pytest.toml": "", ".pytest.toml": "", "pytest.ini": "", ".pytest.ini": "",
           "pyproject.toml": r"^\s*\[\s*tool\.pytest(\.ini_options)?\s*\]", "tox.ini": r"^\[pytest\]",
           "setup.cfg": r"^\[tool:pytest\]"}
# one id a line and a closing count, whatever the project's addopts and settings say; the project's folder is the root
COLLECT_IDS = ["-o", "verbosity_test_cases=-1", "--color=no", "--capture=fd", "--disable-warnings"]
COLLECT = ["--collect-only", "--verbosity=-1", *COLLECT_IDS, "--rootdir=.", "--confcutdir=."]
# the selector, `path::name` with any classes between, and the row id; a plugin's or doctest's name need not be an
# identifier, so a name part only has to start with a non-space and hold no bracket
TEST_ID = re.compile(r"((?=\S)(?:(?!::).)+(?:::(?=\S)(?:(?!::)[^\[\]])+)+)(?:\[(.*)\])?")
COLLECTION_COUNT = r"(?:no|(\d+)(?:/\d+)?) tests? collected"
STDERR_TO_STDOUT = re.compile(r"2>&[ \t]*1(?=[ \t]|$)")
SHELL_TOKEN = re.compile(r"""2>&[ \t]*1(?=[ \t]|$)|(?:'[^']*'|"(?:\\.|[^"\\])*"|\\.|[^ \t'"\\;|&<>()])+|[^ \t]""")
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*=")
COLLECTION_PLUGIN = """\
import json
from pathlib import Path

def pytest_collection_finish(session):
    config = session.config
    Path(__file__).with_suffix(".json").write_text(
        json.dumps([str(config.rootpath), config.getoption("junitprefix", None) or ""]),
        encoding="utf-8",
    )
"""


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


def collected_tests(runner: Runner, folder: str, command: str) -> dict[str, str] | None:
    tokens = _suite_tokens(command, folder)
    if tokens is None:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="pd-collection-") as scratch:
            plugin = Path(scratch) / "_pd_suite_collection.py"
            plugin.write_text(COLLECTION_PLUGIN, encoding="utf-8")
            shell = _collection_command(command, tokens, plugin)
            run = runner.run(["sh", "-c", shell], folder, timeout=TIMEOUT)
            ids = _collection_ids(run, decorated=True)
            if not ids:
                return {}
            root, prefix = json.loads(plugin.with_suffix(".json").read_text(encoding="utf-8"))
            names = _result_names(ids, root, folder)
            return {f"{prefix}.{key}": value for key, value in names.items()} if prefix else names
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"pytest collection: {error}") from error


def _suite_tokens(command: str, folder: str) -> list[re.Match[str]] | None:
    if "\n" in command or "\r" in command:
        return None
    tokens = [token for token in SHELL_TOKEN.finditer(command) if not STDERR_TO_STDOUT.fullmatch(token[0])]
    try:
        raw = shlex.split(" ".join(token[0] for token in tokens))
    except ValueError:
        return None
    parsed = parse_commands(command, folder)
    if len(parsed) != 1 or parsed[0].reads or parsed[0].writes:
        return None
    if raw != [word.text for word in parsed[0].words] or not all(word.known for word in parsed[0].words):
        return None
    start = executable_index(parsed[0].words)
    if not all(ASSIGNMENT.match(token[0]) for token in tokens[:start]):
        return None
    return tokens[:start] if _pytest_program(raw[start:]) else None


def _pytest_program(args: list[str]) -> bool:
    if args and os.path.basename(args[0]) in ("uv", "poetry") and args[1:2] == ["run"]:
        args = args[2:]
    if not args or "--" in args:
        return False
    program = os.path.basename(args[0])
    return program in ("pytest", "py.test") or (
        re.fullmatch(r"python(?:3(?:\.\d+)?)?", program) is not None and args[1:3] == ["-m", "pytest"]
    )


def _collection_command(command: str, assignments: list[re.Match[str]], plugin: Path) -> str:
    directory = shlex.quote(str(plugin.parent))
    pythonpath = next((token for token in reversed(assignments) if token[0].startswith("PYTHONPATH=")), None)
    if pythonpath is None:
        shell = f'PYTHONPATH={directory}${{PYTHONPATH:+:$PYTHONPATH}} {command}'
    else:
        offset = pythonpath.start() + len("PYTHONPATH=")
        shell = f"{command[:offset]}{directory}:{command[offset:]}"
    return f"{shell} -p {plugin.stem} --collect-only --verbosity=0 {shlex.join(COLLECT_IDS)}"


def _result_names(ids: list[re.Match[str]], root: str, folder: str) -> dict[str, str]:
    top = Path(os.path.abspath(folder))
    resolved_top = top.resolve()
    names = {}
    for found in ids:
        selector, row = found.groups()
        path, *parts = selector.split("::")
        absolute = Path(os.path.abspath(os.path.join(root, path)))
        relative_top = top if absolute.is_relative_to(top) else resolved_top
        if not absolute.is_relative_to(relative_top) or not absolute.resolve().is_relative_to(resolved_top):
            raise RuntimeError(f"pytest collected a test outside {folder}: {found[0]}")
        relative = absolute.relative_to(relative_top).as_posix()
        classname = ".".join([path.removesuffix(".py").replace("/", "."), *parts[:-1]])
        suffix = f"[{row}]" if row is not None else ""
        key = f"{classname}::{parts[-1]}{suffix}"
        if key in names:
            raise RuntimeError(f"pytest collected tests with the same JUnit identity: {key}")
        names[key] = f"{relative}::{found[0].split('::', 1)[1]}"
    return names


def suite_results(path: str) -> dict[str, str]:
    try:
        root = ET.parse(path).getroot()
        if root.tag not in ("testsuites", "testsuite"):
            raise ValueError("expected a JUnit root")
        return _result_statuses(root)
    except (OSError, ET.ParseError, LookupError, ValueError) as error:
        raise ValueError(f"JUnit results at {path}: {error}") from error


def matches_removal(test: str, selectors: list[str]) -> bool:
    path, separator, name = test.partition("::")
    unparametrized = path + separator + name.partition("[")[0]
    return any(selector == test or selector == unparametrized or unparametrized.startswith(f"{selector}::")
               for selector in selectors)


def _result_statuses(root: ET.Element) -> dict[str, str]:
    results: dict[str, str] = {}
    for case in root.iter("testcase"):
        classname, name = case.get("classname"), case.get("name")
        if classname is None or not name:
            raise ValueError(f"missing testcase identity in {case.attrib}")
        status = _case_status(case)
        if status is None:
            continue
        if not classname:
            raise ValueError(f"missing testcase identity in {case.attrib}")
        key = f"{classname}::{name}"
        if key in results:
            if {results[key], status} != {"failure", "error"}:
                raise ValueError(f"ambiguous testcase result for {key}")
            status = "failed"
        results[key] = status
    return {key: "failed" if status in ("error", "failure") else status for key, status in results.items()}


def _case_status(case: ET.Element) -> str | None:
    statuses = {child.tag for child in case if child.tag in ("failure", "error", "skipped")}
    if "skipped" in statuses and len(statuses) > 1:
        raise ValueError(f"contradictory statuses for testcase {case.attrib}")
    if statuses == {"skipped"} and all(
        skip.get("message") == "collection skipped" and "type" not in skip.attrib for skip in case.findall("skipped")
    ):
        return None
    return next(iter(statuses), "passed") if len(statuses) < 2 else "failed"


def _collected(runner: Runner, folder: str, command: list[str]) -> dict[str, list[str]]:
    run = runner.run(command, folder, timeout=TIMEOUT)
    cases: dict[str, list[str]] = {}
    for selector, row in (found.groups("") for found in _collection_ids(run)):
        cases.setdefault(selector, []).append(row)
    return cases


def _collection_ids(run: Completed, decorated: bool = False) -> list[re.Match[str]]:
    if run.code not in (0, 5):  # 5: no tests
        raise RuntimeError(f"pytest's collection ended with status {run.code}:\n{(run.out + run.err).strip()}")
    lines = [line for line in run.out.split("\n") if "::" in line]
    ids = [found for line in lines if (found := TEST_ID.fullmatch(line))]
    output = re.sub(r"^=+ (.+ in .+) =+$", r"\1", run.out, flags=re.MULTILINE) if decorated else run.out
    said = re.findall(rf"^{COLLECTION_COUNT}", output, re.MULTILINE)
    if said != [str(len(lines) or "")] or len(ids) != len(lines):
        raise RuntimeError(f"pytest's output does not read as a collection:\n{(run.out + run.err).strip()}")
    return ids
