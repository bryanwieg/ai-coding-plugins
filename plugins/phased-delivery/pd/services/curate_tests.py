import io
import itertools
import os
import re
import shutil
import tempfile
from typing import NamedTuple

from pd.data.plan import call_schema, is_test
from pd.effects.system import Git, Runner
from pd.rules.gate import added_tests
from pd.rules.phase_tests import drop_test
from pd.services.calls import route
from pd.services.planner_call import PLANNING_TOOLS, report_problem, routed_report
from pd.services.run_context import Halt, say
from pd.services.tools import standalone_context

KIND = "test-curator"
BATCH_BYTES = 40_000
DROPPED_BY_NAME = (".py", ".go")  # the languages drop_test reads
DUPLICATE = 6  # check number in the test-curator guide


class Noted(NamedTuple):
    name: str  # a test's selector or a file's path
    why: str


class Curation(NamedTuple):
    removed: list[Noted]
    refused: list[Noted]
    not_judged: list[Noted]
    records: str


class _Judged(NamedTuple):
    path: str
    source: bytes
    tests: list[dict]

    @property
    def text(self) -> str:
        return self.source.decode()

    @property
    def lines(self) -> list[str]:
        return list(io.StringIO(self.text))  # reported line ranges count only LF

    @property
    def removals(self) -> list[dict]:
        return [t for t in self.tests if t["verdict"] == "remove"]


def curate(top: str, named: list[str], offered: tuple[str, str], *, phase: str | None = None) -> Curation:
    """Judge committed tests and apply removals to the working tree. offered is the available-models file and model
    table, in that order. Halt leaves the working tree unchanged."""
    records = os.path.realpath(tempfile.gettempdir())
    if os.path.commonpath([records, top]) == top:
        raise ValueError(f"the temporary folder {records} is inside {top}; set TMPDIR to a folder outside it")
    git = Git(top, Runner())
    with git.worktree(git.head(), hooks=phase is None) as where:
        checkout = os.path.realpath(where)
        sources, unread = _sources(checkout, named)
        ctx = standalone_context(tempfile.mkdtemp(prefix="curate-tests-"), checkout, offered)
        ctx.feed_phase = phase
        say(f"call records: {ctx.work}")
        guards = _required_files(checkout, sources)
        files, unjudged = _judge(ctx, _batches(sources))
    kept = {t["test"] for t in itertools.chain.from_iterable(map(_kept, files))}
    outcomes = [_delete(top, file, kept, guards) for file in files]
    return Curation(list(itertools.chain.from_iterable(removed for removed, _ in outcomes)),
                    list(itertools.chain.from_iterable(refused for _, refused in outcomes)),
                    sorted(unread + unjudged), ctx.work)


def _sources(checkout: str, named: list[str]) -> tuple[dict[str, bytes], list[Noted]]:
    tracked = Git(checkout, Runner()).tracked()
    unknown = sorted(set(named) - set(tracked))
    if unknown:
        raise ValueError(f"not a tracked file, relative to the repository's top folder: {', '.join(unknown)}")
    sources, unread = {}, []
    for path in sorted(p for p in tracked if is_test(p) or p in named):
        full = os.path.join(checkout, path)
        if os.path.islink(full) or not os.path.isfile(full):
            unread.append(Noted(path, "it is a symlink or not a regular file"))
            continue
        with open(full, "rb") as f:
            source = f.read()
        try:
            source.decode()
        except UnicodeDecodeError:
            unread.append(Noted(path, "it is not UTF-8 text"))
        else:
            sources[path] = source
    return sources, unread


def _required_files(checkout, sources):
    path = os.path.join(checkout, "CONVENTIONS.md")
    if os.path.islink(path) or not os.path.isfile(path):
        return set()
    names = set()
    with open(path) as rules:
        for line in rules:
            cell = line.rstrip(" |\n").rpartition("|")[2].strip()
            if cell.startswith("test"):
                names.update(re.findall(r"`([^`]+)`", cell))
    return {path for path in sources if any(path == name or path.endswith("/" + name) for name in names)}


def _batches(sources: dict[str, bytes]) -> list[dict[str, bytes]]:
    batches, size = [], 0
    for path, source in sources.items():
        if not batches or size + len(source) > BATCH_BYTES:
            batches.append({})
            size = 0
        batches[-1][path] = source
        size += len(source)
    return batches


def _judge(ctx, batches: list[dict[str, bytes]]) -> tuple[list[_Judged], list[Noted]]:
    files, unjudged = [], []
    for number, batch in enumerate(batches):
        try:
            judged, missed = _judge_batch(ctx, batch)
        except Halt as halt:
            if halt.reason != "no-tool":
                raise
            left = itertools.chain.from_iterable(batches[number:])
            return files, unjudged + [Noted(path, str(halt)) for path in left]
        files += judged
        unjudged += missed
    return files, unjudged


def _judge_batch(ctx, batch: dict[str, bytes]) -> tuple[list[_Judged], list[Noted]]:
    work = next(iter(batch))
    pair = {**route(ctx, KIND, {}, {"work": work}), "json_schema": call_schema(KIND), "tools": PLANNING_TOOLS}
    inputs = ["- Test files, relative to the repository's top folder:", *(f"  - {path}" for path in batch)]
    result, changed = routed_report(ctx, KIND, f"{KIND} {work}", inputs, pair)
    problem = f"it changed {', '.join(changed)}" if changed else report_problem(result, KIND)
    if problem:
        return [], [Noted(path, f"its judge's call does not count: {problem}") for path in batch]
    entries = result.structured["files"]
    reported = {path: [e["tests"] for e in entries if e["path"] == path] for path in batch}
    return ([_Judged(path, batch[path], list(itertools.chain(*tests))) for path, tests in reported.items() if tests],
            [Noted(path, "its judge's report leaves it out") for path, tests in reported.items() if not tests])


def _kept(file: _Judged) -> list[dict]:
    return [t for t in file.tests if t["verdict"] == "keep" and t["test"].partition("::")[0] == file.path]


def _delete(top: str, file: _Judged, kept: set[str], guards: set[str]) -> tuple[list[Noted], list[Noted]]:
    """(the tests deleted from file in top, the removals refused)."""
    if file.path in guards:
        return [], [Noted(t["test"], "CONVENTIONS.md requires this test file") for t in file.removals]
    try:
        objections = [(t, _objection(t, file, kept)) for t in file.removals]
        text, failed = _drop(file, [t for t, why in objections if why is None])
    except (MemoryError, RecursionError):  # ast.parse can raise either on too deep a source
        return [], [Noted(t["test"], "the file is nested too deeply to be parsed") for t in file.removals]
    refused = [Noted(t["test"], why) for t, why in objections if why] + failed
    names = {r.name for r in refused}
    removed = [Noted(t["test"], t["reason"]) for t in file.removals if t["test"] not in names]
    problem = _replace(top, file, text) if removed else None
    if problem:
        return [], refused + [Noted(r.name, problem) for r in removed]
    return removed, refused


def _objection(test: dict, file: _Judged, kept: set[str]) -> str | None:
    path, _, name = test["test"].partition("::")
    if path != file.path:
        return f"it is reported under another file, {file.path}"
    if not name and (len(file.tests) > 1 or added_tests({path: ("", file.text)})):
        return "it is the whole file, and the file or its report names other tests"
    cover = test["covered_by"]
    if (cover or DUPLICATE in test["failed"]) and cover not in kept:
        return f"it is a duplicate, and its cover {cover} is not a test that stays" if cover else \
            "it is a duplicate, and the report names no cover"
    others = [t["test"] for t in file.tests if t is not test]
    if (any(_same(file, test["test"], other) for other in others)
            or any(_same(file, t["test"], test["test"]) for t in _kept(file))):
        return "another entry of the report names the same test, one inside it or a test that stays around it"
    return None


def _same(file: _Judged, selector: str, other: str) -> bool:
    if other == selector or other.startswith(f"{selector}::"):
        return True
    name = selector.partition("::")[2]
    return (file.path.endswith(DROPPED_BY_NAME) and other.endswith(f"::{name}")
            and not _apart(file, name, other.partition("::")[2]))


def _apart(file: _Judged, name: str, other: str) -> bool:
    """drop_test can resolve a bare Python method name when there is no exact match."""
    try:
        return drop_test(file.path, file.text, name) != drop_test(file.path, file.text, other)
    except (ValueError, SyntaxError, StopIteration):
        return False


def _drop(file: _Judged, tests: list[dict]) -> tuple[str | None, list[Noted]]:
    """(file's text without tests, None when the file itself is the test, the removals refused)."""
    if [t["test"] for t in tests] == [file.path]:
        return None, []
    return (_drop_named if file.path.endswith(DROPPED_BY_NAME) else _drop_ranges)(file, tests)


def _drop_named(file: _Judged, tests: list[dict]) -> tuple[str, list[Noted]]:
    if file.text.splitlines(keepends=True) != file.lines:
        # drop_test finds a test by its parser's line numbers and cuts by splitlines, which count these differently
        return file.text, [Noted(t["test"], "the file holds a line-breaking character other than a newline")
                           for t in tests]
    text, failed = file.text, []
    for selector in [t["test"] for t in tests]:
        try:
            text = drop_test(file.path, text, selector.partition("::")[2])
        except StopIteration:
            failed.append(Noted(selector, "the line that closes it was not found"))
        except (ValueError, SyntaxError) as error:
            failed.append(Noted(selector, str(error)))
    return text, failed


def _drop_ranges(file: _Judged, tests: list[dict]) -> tuple[str, list[Noted]]:
    problems = [(t, _range_problem(t, file)) for t in tests]
    cut = [range(t["first"], t["last"] + 1) for t, why in problems if why is None]
    left = [line for number, line in enumerate(file.lines, 1) if not any(number in lines for lines in cut)]
    return "".join(left), [Noted(t["test"], why) for t, why in problems if why]


def _range_problem(test: dict, file: _Judged) -> str | None:
    first, last, lines = test["first"], test["last"], file.lines
    if first is None or last is None:
        return "the report gives no line range for it"
    if not first <= last <= len(lines):
        return f"lines {first}-{last} are no range of the file's {len(lines)} lines"
    name = test["test"].rpartition("::")[2]
    if not name.strip() or name not in lines[first - 1]:
        return f"line {first} does not hold its name"
    ranges = [(t["first"], t["last"]) for t in file.removals if t is not test and t["first"] and t["last"]]
    if any(start <= last and first <= end for start, end in ranges):
        return f"lines {first}-{last} overlap another removal"
    names = "|".join(re.escape(t["test"].rpartition("::")[2]) for t in _kept(file))
    # not the first line: a kept test of another group may have the same name
    held = re.search(rf"(?<!\w)({names})(?!\w)", "".join(lines[first:last])) if names else None
    if held:
        return f"lines {first}-{last} hold the name of a test that stays, {held[1]}"
    return None


def _replace(top: str, file: _Judged, text: str | None) -> str | None:
    """None for text requests deletion. A returned string gives the reason for refusing the change."""
    full = os.path.join(top, file.path)
    if os.path.realpath(full) != full:
        return "the file is a symlink or lies behind one"
    try:
        with open(full, "rb") as f:
            current = f.read()
        if current != file.source:
            return "the file is no longer as it was judged"
        if text is None:
            os.remove(full)
            return None
        replace_curated_file(full, text.encode())
    except OSError as error:
        return f"the file cannot be changed: {error}"
    return None


def replace_curated_file(target: str, content: bytes) -> None:
    """Replace target atomically and preserve its mode."""
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(target), prefix=".curate-tests-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(content)
        shutil.copymode(target, temporary)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
