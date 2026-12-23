"""What a call read, in all and beyond its inputs' excerpts, and how often it ran tests, read from its stream.jsonl."""

import math
import os
import re
import shlex
from collections.abc import Iterator
from fnmatch import fnmatchcase
from getopt import GetoptError, gnu_getopt
from itertools import chain, dropwhile
from typing import NamedTuple

from pd.data.files import json_object
from pd.effects.commands import blocks
from pd.effects.shell import Command, Word, parse_commands, word_paths

RUNS = (["go", "test"], ["npm", "test"], ["yarn", "test"], ["pnpm", "test"], ["cargo", "test"])
SHELLS = ("sh", "bash", "dash", "ksh", "zsh")
SEARCHES = ("rg", "grep", "git grep")
ENDS = ("0123456789n:c:qv", "lines= bytes= quiet silent verbose")
MATCHES = ("ignore-case line-number word-regexp line-regexp invert-match fixed-strings with-filename no-filename "
           "only-matching text after-context= before-context= context= regexp= color=")
# The supported readers' options, as getopt takes them. Any other option may keep a reader from reading its files (a
# listing, a quiet search, `--include`, `-m 0`) or changes what it prints, so a command with one earns nothing.
READERS = {
    "cat": ("AbeEntTuv", "number number-nonblank show-all"),
    "nl": ("b:w:s:", ""),
    "sed": ("n", "quiet silent"),
    "head": ENDS,
    "tail": ENDS,
    "rg": ("inwxvFPHIosSNUuapA:B:C:e:g:t:T:M:r:",
           f"{MATCHES} case-sensitive smart-case no-line-number multiline hidden no-ignore no-heading heading column "
           "pretty trim pcre2 glob= iglob= type= type-not= sort= max-columns= replace="),
    "grep": ("0123456789inwxvFEGPHhosarRA:B:C:e:", f"{MATCHES} extended-regexp perl-regexp recursive no-messages"),
    "git grep": ("0123456789inwvFEGPHhoapWA:B:C:e:", f"{MATCHES} extended-regexp perl-regexp show-function"),
}
NUMBERED = (("nl", [("-b", "a")]), ("cat", [("-n", "")]), ("cat", [("--number", "")]))  # number each source line
# A quoted part that stays one word whatever its variables hold.
QUOTED = re.compile(r"""\\.|'[^']*'|"(?:\\.|[^"\\`$]|\$(?![@({]))*\"""", re.DOTALL)
# What parse_commands does not tell apart, in a command as _unquoted leaves it: an unsettled expansion, grouping, a
# background command, an input redirection by descriptor or of no file, and a shell's operands from its script's.
LOST = re.compile(r"""["'`$(){}]|(?<![&>])&(?![&>])|\d<|<[<&>]|(?:sh|\0)(?=[\s<>]).*\s-l?c\b""", re.DOTALL)
# A here-document whose body the shell takes literally, as its delimiter is quoted.
LITERAL = re.compile(r"""((?<!<)<<-?[ \t]*(['"\\])([\w.-]+)[^\n]*\n)(?:[^\n]*\n)*?\t*\3(?=\n|$)""")
IN_QUOTES = re.compile(r'\\.|\$\(|"', re.DOTALL)
OUTSIDE_QUOTES = re.compile(r"""\\.|\$'(?:\\.|[^'\\])*'|'[^']*'|(?<!\S)\#[^\n]*|\$\(|[()"]""", re.DOTALL)


class _Reader(NamedTuple):
    """A supported reader's command."""
    name: str
    options: list[tuple[str, str]]
    script: str  # sed's
    paths: list[str]


def opened_files(top: str, stream: str) -> list[str]:
    """The repository files the completed tool uses of the stream file read."""
    spans = chain.from_iterable(_use_spans(top, b) for b in completed_uses(stream))
    return list(dict.fromkeys(os.path.relpath(path, top) for path, _, _ in spans))


def completed_uses(stream: str) -> Iterator[dict]:
    """The tool_use blocks of the stream whose tool_result is not is_error, each with that block as its `result`; a
    background command's result tells only that it started, so its use is left out."""
    waiting = {}
    for kind, block in _stream_blocks(stream):
        if (kind, block.get("type")) == ("assistant", "tool_use") and block.get("id"):
            waiting[str(block["id"])] = block
        elif (kind, block.get("type")) == ("user", "tool_result"):
            use = waiting.pop(str(block.get("tool_use_id")), None)
            if use and not block.get("is_error") and not _given(use, "run_in_background"):
                yield {**use, "result": block}


def tool_uses(stream):
    """The tool_use blocks of the stream's assistant events, a subagent's included."""
    yield from (b for kind, b in _stream_blocks(stream) if kind == "assistant" and b.get("type") == "tool_use")


def _stream_blocks(stream):
    with open(stream, encoding="utf-8", errors="replace") as f:
        for event in map(json_object, f):
            yield from ((event.get("type"), b) for b in blocks(event or {}))


def _in_repository(top, path):
    """Whether path is a file of the repository, its links followed; not when a `..` after a link makes the file
    another one than the path's text says."""
    real = os.path.realpath(path)
    return (os.path.isfile(path) and real == os.path.realpath(os.path.normpath(path))
            and not _above(os.path.relpath(path, top)) and not _above(os.path.relpath(real, os.path.realpath(top))))


def _above(rel):
    return rel == ".." or rel.startswith("../")


def measures(top, out):
    """{beyond_pack, test_runs} of the call whose folder is OUT, from its stream.jsonl; {} without one."""
    stream = os.path.join(out, "stream.jsonl")
    if not os.path.isfile(stream):
        return {}
    with open(os.path.join(out, "inputs.md")) as f:
        excerpts = [(p, int(a), int(b)) for p, a, b in re.findall(r"^### (.+):(\d+)-(\d+)$", f.read(), re.MULTILINE)]
    reads = chain.from_iterable(tool_reads(top, b)[0] for b in completed_uses(stream))
    return {"beyond_pack": sum(outside(r, excerpts) for r in reads),
            "test_runs": sum(map(_use_tests, tool_uses(stream)))}


def tool_reads(top, b):
    """([(path, first, last)] of lines read, tests run) of the completed tool use B."""
    return [*chain.from_iterable(span(top, *read) for read in _use_spans(top, b))], _use_tests(b)


def _given(use, name):
    """The value the tool use's input gives name, else None."""
    args = use.get("input")
    return args.get(name) if isinstance(args, dict) else None


def _use_spans(top, use):
    """[(path, first, last)] of each repository file the completed tool use read, as span takes them; a file read with
    no line known to be shown is (path, 1, 0)."""
    path, command = _given(use, "file_path"), _given(use, "command")
    try:
        if use.get("name") == "Read" and isinstance(path, str):
            return _file_spans(top, os.path.join(top, path), use)
        if use.get("name") == "Bash" and isinstance(command, str):
            return _bash_spans(top, command, use["result"])
    except (OverflowError, TypeError, ValueError):
        return []  # the model wrote a path that can be none, such as one with a NUL, or a number int does not take
    return []


def _file_spans(top, path, use):
    first, limit = int(_given(use, "offset") or 1), int(_given(use, "limit") or 2000)
    return [(path, first, first + limit - 1)] if first > 0 and limit > 0 and _in_repository(top, path) else []


def _bash_spans(top, command, result):
    """The spans of a shell command of literal `cd`s joined by `&&`, then one reader or a numbered pipeline; none for
    any other, as its success does not prove each part ran."""
    # shortcut: each command starts in top; follow the tool's own folder when a `cd` is seen to last between its calls
    text = unwrapped(command)
    if LOST.search(QUOTED.sub(_unquoted, text)):
        return []
    commands = parse_commands(command, top)  # a wrapper's script keeps what its own quotes left unsettled
    run = [*dropwhile(_moves, commands)]
    moved = len(commands) - len(run)
    readers = [_reader(c) for c in run]
    if [c.before for c in commands] != ["", *["&&"] * moved, *["|"] * (len(run) - 1)] or None in readers:
        return []
    if len(readers) == 1:
        return _reader_spans(top, readers[0]) if _ran(readers[0], moved, result) else []
    return _numbered_spans(top, readers, _output(result))


def unwrapped(command: str) -> str:
    """command without the `<shell> -lc` or `<shell> -c` wrapper it runs in."""
    try:
        words = shlex.split(command)
    except ValueError:
        return command
    wrapped = len(words) == 3 and words[1] in ("-lc", "-c") and os.path.basename(words[0]) in SHELLS
    return words[2] if wrapped else command


def _unquoted(part: re.Match) -> str:
    """What a QUOTED part adds to its word when that can be a part of a program's or an option's name, else a NUL."""
    text = part[0].replace("\\\n", "")
    plain = text[1:] if text.startswith("\\") else text[1:-1]
    return plain if re.fullmatch(r"[\w./-]*", plain) else "\0"


def _moves(command):
    return [w.text for w in command.words[:1]] == ["cd"] and len(command.words) == 2 and not (
        command.reads or command.writes)


def _ran(reader, moved, result):
    """Whether the completed result shows that reader ran: a search's exit 1, no error to the tools, may be a failed
    `cd`'s or, with output, another program's."""
    if reader.name not in SEARCHES:
        return True
    code = result.get("exit_code")
    return code == 0 if moved else code != 1 or not _output(result).strip()


def _output(result):
    content = result.get("content") or ""
    if isinstance(content, str):
        return content
    return "\n".join(str(b.get("text") or "") for b in content if isinstance(b, dict))


def _reader(command: Command) -> _Reader | None:
    """The supported reader command runs with its output shown; None for any other command or an unsettled file."""
    words = bare(command.words)
    name = program(words)
    if name not in READERS or command.writes or command.folder is None:
        return None
    shorts, longs = READERS[name]
    # the glob keeps what was quoted, the NUL an unsettled word apart from a literal one
    tokens = [w.glob if w.known else f"{w.text}\0" for w in words]
    given = dict(zip(tokens, words))
    try:
        options, rest = gnu_getopt(tokens[len(name.split()):], shorts, longs.split())
    except GetoptError:
        return None
    names = {key for key, _ in options}
    operands = [given[x] for x in rest]
    if any(map(_may_be_option, [*command.words[:-len(words)], *operands])):
        return None
    scripted = name == "sed" or (name in SEARCHES and not names & {"-e", "--regexp"})
    script = operands[0].text if operands else ""
    # these search the folder, not their input
    no_input = name == "git grep" or names & {"-r", "-R", "--recursive"}
    inputs = [] if no_input else command.reads[-1:]
    named = operands[scripted:]
    files = [w for w in named if w.text != "-"]  # `-` is the reader's input
    if name == "sed" and 0 < len(files) < len(named):
        return None  # sed counts its input's lines, which nothing here tells, with the files'
    paths = _operand_paths(files or inputs, command.folder)
    return None if paths is None else _Reader(name, options, script, paths)


def _may_be_option(word):
    """Whether word begins with an unsettled expansion, which may make it any option."""
    return not word.known and word.text.startswith(("$", "`"))


def _operand_paths(words, folder):
    """The paths the file operands words name from folder; None when one is unsettled or cannot be read."""
    if not all(w.known and not w.glob.startswith("~") for w in words):
        return None
    named = [os.path.join(folder, w.text) for w in words]
    if any(os.path.realpath(p) != os.path.realpath(os.path.normpath(p)) for p in named):
        return None  # a `..` after a link
    if any(_globs_input(w, folder) for w in words):
        return None
    paths = [*chain.from_iterable(word_paths(_whole(w), folder) for w in words)]
    return paths if all(os.access(p, os.R_OK) for p in paths) else None


def _globs_input(word, folder):
    """Whether word is a glob the shell expands to a plain `-`, which a reader takes as its input, not as that file."""
    return word.text != "-" and fnmatchcase("-", word.glob) and os.path.lexists(os.path.join(folder, "-"))


def _whole(word: Word) -> Word:
    """word as a path only, where word_paths would also take the value of `NAME=value` or `--name=value`."""
    return word if os.path.isabs(word.text) else Word(f"./{word.text}", f"./{word.glob}", True)


def _reader_spans(top, reader):
    files = [p for p in reader.paths if _in_repository(top, p)]
    if reader.name in SEARCHES:
        return [(p, 1, 0) for p in files]
    if reader.name == "sed":
        return [x for x in _sed_spans(reader) if x[0] in files]
    if reader.name in ("head", "tail"):
        return _end_spans(reader, files)
    return [(p, 1, math.inf) for p in files]


def _numbered_spans(top, readers, output):
    """The spans of a pipeline that numbers a file's lines and then selects some: each selected line whose number its
    output shows, as the pipeline's exit is the last command's and does not tell that the first one ran."""
    first, last = readers if len(readers) == 2 else (None, None)
    if first is None or (first.name, first.options) not in NUMBERED or len(first.paths) != 1:
        return []
    by_bytes = any(key in ("-c", "--bytes") for key, _ in last.options)
    if last.name not in ("sed", "head", "tail") or last.paths or by_bytes:
        return []
    [path] = first.paths
    selected = [*chain.from_iterable(span(top, *x) for x in _reader_spans(top, last._replace(paths=[path])))]
    shown = sorted(set(map(int, re.findall(r"^ *(\d+)\t", output, re.MULTILINE))))
    return [(path, n, n) for n in shown if excerpted(os.path.relpath(path, top), n, selected)]


def _sed_spans(reader):
    """The spans `sed -n` prints by line ranges; sed counts the lines of all its files as one text's."""
    parts = [re.fullmatch(r"\s*(\d+)(?:,(\d+|\$))?p\s*", x) for x in reader.script.split(";")]
    if not reader.options or not all(parts):
        return []
    ranges = [(int(m[1]), math.inf if m[2] == "$" else max(int(m[1]), int(m[2] or 0))) for m in parts]
    found, before = [], 0
    for path in reader.paths:
        found += [(path, max(1, first - before), last - before) for first, last in ranges]
        before += length(path) or 0
    return found


def _end_spans(reader, files):
    digits = "".join(key[1:] for key, _ in reader.options if key[1:].isdigit())
    counts = [(key in ("-c", "--bytes"), value) for key, value in reader.options if value]
    by_bytes, count = counts[-1] if counts else (False, digits or "10")
    if not re.fullmatch(r"[1-9]\d*" if by_bytes else r"\+?[1-9]\d*", count):
        return []
    n = int(count)
    if by_bytes:
        return [(p, *_byte_lines(p, reader.name, n)) for p in files]
    if reader.name == "head":
        return [(p, 1, n) for p in files]
    return [(p, n if count.startswith("+") else max(1, (length(p) or 0) - n + 1), math.inf) for p in files]


def _byte_lines(path, name, n):
    """(first, last) line that the first n bytes of the file, or for tail the last n, touch."""
    with open(path, "rb") as f:
        data = f.read()
    start, end = (0, n) if name == "head" else (max(0, len(data) - n), len(data))
    shown = data[start:end]
    first = data[:start].count(b"\n") + 1
    return first, first - 1 + shown.count(b"\n") + (shown[-1:] not in (b"", b"\n"))


def outside(read, excerpts):
    """The count of the lines of READ (path, first, last) in no excerpt."""
    path, a, z = read
    return sum(1 for n in range(a, z + 1) if not excerpted(path, n, excerpts))


def excerpted(path, n, excerpts):
    """Whether line N of PATH is in one of EXCERPTS, each (path, first, last)."""
    return any(p == path and x <= n <= y for p, x, y in excerpts)


def length(path):
    try:
        with open(path, "rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return None


def span(top, path, first, last):
    """[(path, first, last)] of lines read of a repository file, the path repository-relative and LAST clipped to the
    file's length; nothing when no line is left or the file cannot be read."""
    end = min(last, length(path) or 0)
    return [(os.path.relpath(path, top), first, end)] if first <= end else []


def bare(words: list[Word]) -> list[Word]:
    """The words after leading VAR=value assignments and 'timeout N'."""
    if words and re.match(r"[A-Za-z_]\w*=", words[0].text):
        return bare(words[1:])
    return bare(words[2:]) if words and words[0].text == "timeout" else words


def program(words: list[Word]) -> str:
    """The name of the program words run, `git grep` for that one; empty without words."""
    name = os.path.basename(words[0].text) if words else ""
    return "git grep" if name == "git" and [w.text for w in words[1:2]] == ["grep"] else name


def _use_tests(use):
    """The test commands of a Bash use, those in its command substitutions included."""
    command = _given(use, "command")
    if use.get("name") != "Bash" or not isinstance(command, str):
        return 0
    text = unwrapped(command)
    commands = chain.from_iterable(parse_commands(x, os.sep) for x in (text, *_substitutions(text)))
    return sum(tested(c.words) for c in commands)


def _substitutions(command):
    """The text of each `$(...)` the shell runs in command, nested ones too; none in single quotes or in the body of a
    here-document with a quoted delimiter, as the shell does not read those."""
    text = LITERAL.sub(r"\1", command)
    found, opened, at = [], [], 0  # opened: each open `"`, `(` and, as the start of its text, `$(`
    while part := (IN_QUOTES if opened[-1:] == ['"'] else OUTSIDE_QUOTES).search(text, at):
        at = part.end()
        closes = opened[-1:] == ['"'] if part[0] == '"' else part[0] == ")" and opened
        if closes:
            start = opened.pop()
            found += [text[start:part.start()]] if isinstance(start, int) else []
        elif part[0] in ("$(", "(", '"'):
            opened.append(at if part[0] == "$(" else part[0])
    return found


def tested(words):
    """1 when the simple command runs tests, else 0."""
    run = [w.text for w in bare(words)]
    name, rest = (os.path.basename(run[0]), run[1:]) if run else ("", [])
    if name in ("python", "python3"):
        return int(any(rest[i:i + 2] in (["-m", "pytest"], ["-m", "unittest"]) for i in range(len(rest))))
    return int(name in ("pytest", "py.test", "phpunit") or [name, *rest[:1]] in RUNS or [name, *rest[:2]] == ["npm", "run", "test"])
