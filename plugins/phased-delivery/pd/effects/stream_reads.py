import glob
import math
import os
import re
import shlex
from collections.abc import Iterator
from getopt import GetoptError, gnu_getopt
from itertools import chain, dropwhile, takewhile
from typing import NamedTuple

from pd.data.files import json_object
from pd.effects.commands import blocks
from pd.effects.shell import Command, Word, parse_commands, shell_script_index
from pd.effects.system import Git, Runner

RUNS = (["go", "test"], ["npm", "test"], ["yarn", "test"], ["pnpm", "test"], ["cargo", "test"])
SEARCHES = ("rg", "grep", "git grep")
ENDS = ("0123456789n:c:qv", "lines= bytes= quiet silent verbose")
MATCHES = ("ignore-case line-number word-regexp line-regexp invert-match fixed-strings with-filename no-filename "
           "only-matching text after-context= before-context= context= regexp=")
# The supported readers' options, as getopt takes them, `=?` for a value that only `--name=value` gives. Any other
# option may keep a reader from reading its files (a listing, a quiet search, `--include`, `-m 0`) or changes what it
# prints, so a command with one earns nothing.
READERS = {
    "cat": ("AbeEntTuv", "number number-nonblank show-all"),
    "nl": ("b:w:s:", ""),
    "sed": ("n", "quiet silent"),
    "head": ENDS,
    "tail": ENDS,
    "rg": ("inwxvFPHIosSNUuapA:B:C:e:g:t:T:M:r:",
           (f"{MATCHES} case-sensitive smart-case no-line-number multiline hidden no-ignore no-heading heading column "
            "color= pretty trim pcre2 glob= iglob= type= type-not= sort= max-columns= replace=")),
    "grep": ("0123456789inwxvFEGPHhosarRA:B:C:e:",
             f"{MATCHES} extended-regexp perl-regexp recursive no-messages color=?"),
    "git grep": ("0123456789inwvFEGPHhoapWA:B:C:e:", f"{MATCHES} extended-regexp perl-regexp show-function color=?"),
}
NUMBERED = (("nl", [("-b", "a")]), ("cat", [("-n", "")]), ("cat", [("--number", "")]))  # number each source line
# A quoted part that stays one word whatever its variables hold.
QUOTED = re.compile(r"""\\.|'[^']*'|"(?:\\.|[^"\\`$]|\$(?![@({]))*\"""", re.DOTALL)
# What parse_commands does not tell apart, in a command as _unquoted leaves it: an unsettled expansion, grouping, a
# background command and an input redirection by descriptor or of no file.
LOST = re.compile(r"""["'`$(){}]|(?<![&>])&(?![&>])|\d<|<[<&>]""")
# The word after `timeout` when it is the time and no option; one a variable gives counts for test runs alone, as
# _unquoted hides it from a read.
LIMIT = re.compile(r"(?:\d+\.?\d*|\.\d+)[smhd]?|[$`].*", re.DOTALL)
# A here-document whose body the shell takes literally, as its delimiter is quoted.
LITERAL = re.compile(r"""((?<!<)<<-?[ \t]*(['"\\])([\w.-]+)[^\n]*\n)(?:[^\n]*\n)*?\t*\3(?=\n|$)""")
# The loops and plain variables a command not yet run may name its files with.
LOOP = re.compile(r"\bfor (\w+) in ([^;\n$`]+)[;\n]\s*do\s(.*?)[;\n]\s*done\b", re.DOTALL)
ASSIGNED = re.compile(r"(?:^|[;&\n])\s*(\w+)=([\w./-]+)(?=\s*(?:[;\n]|&&))")
IN_QUOTES = re.compile(r'\\.|\$\(|"', re.DOTALL)
OUTSIDE_QUOTES = re.compile(r"""\\.|\$'(?:\\.|[^'\\])*'|'[^']*'|(?<!\S)\#[^\n]*|\$\(|[()"]""", re.DOTALL)


class _Reader(NamedTuple):
    name: str
    options: list[tuple[str, str]]
    script: str  # sed's
    paths: list[str | None]  # in the order read; None for an input that names no file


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
    """{} when the call folder OUT holds no stream.jsonl."""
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


def asked_spans(top: str, event: dict) -> list[tuple[str, int, float]]:
    """[(absolute path, first, last)] of each line range the PreToolUse event's Read or Bash call would print."""
    tool, given = event.get("tool_name"), event.get("tool_input")
    try:
        if tool == "Read":
            return _file_spans(top, os.path.join(event["cwd"], given["file_path"]), {"input": given})
        if tool == "Bash" and isinstance(given["command"], str):
            return _printed_spans(top, parse_commands(_written_out(unwrapped(given["command"])), event["cwd"]))
    except (KeyError, OSError, OverflowError, RuntimeError, TypeError, ValueError):
        return []  # a call that cannot be judged
    return []


def _written_out(script):
    """script with its `for` loops written out and its plain variables filled in, as the parser leaves a path that holds
    a variable unsettled."""
    def passes(loop):
        if re.match(r"\s*\|(?!\|)", loop.string[loop.end():]):
            return "true"  # the pipe takes the whole loop's output
        return "; ".join(_filled(loop[3], loop[1], word) for word in loop[2].split())

    text = LOOP.sub(passes, script)
    # last first, so that each use takes the nearest value before it
    for found in reversed([*ASSIGNED.finditer(text)]):
        text = text[:found.end()] + _filled(text[found.end():], *found.groups())
    return text


def _filled(script, name, value):
    return re.sub(rf"\$(?:{name}\b|\{{{name}\}})", lambda _: value, script)


def _printed_spans(top, commands):
    """The spans that the readers at the ends of the commands' pipelines would print."""
    found, shown = [], []
    for command, after in zip(commands, [*commands[1:], None]):
        shown = _passed_on(top, shown if command.before == "|" else [], _reader(command))
        if after is None or after.before != "|":
            found += shown
    return found


def _passed_on(top, shown, reader):
    """The spans a pipeline prints once reader is added to it; shown are those of the commands before."""
    if reader is None or reader.name in SEARCHES:
        return []
    if reader.paths != [None]:
        return _reader_spans(top, reader)
    return shown if reader.name in ("cat", "nl") else _selected(reader, shown)


def _given(use, name):
    args = use.get("input")
    return args.get(name) if isinstance(args, dict) else None


def _use_spans(top, use):
    """[(path, first, last)] of each repository file the completed tool use read, as span takes them; a file read with
    no line known to be shown is (path, 1, 0)."""
    path, command = _given(use, "file_path"), use.get("shell_command") or _given(use, "command")
    try:
        if use.get("name") == "Read" and isinstance(path, str):
            return _file_spans(top, os.path.join(top, path), use)
        if use.get("name") == "Bash" and isinstance(command, str):
            return _bash_spans(top, command, use["result"])
    except (OSError, OverflowError, RuntimeError, TypeError, ValueError):
        return []  # a file or git could not be read, or the model wrote no valid path or number
    return []


def _file_spans(top, path, use):
    first, limit = int(_given(use, "offset") or 1), int(_given(use, "limit") or 2000)
    return [(path, first, first + limit - 1)] if first > 0 and limit > 0 and _in_repository(top, path) else []


def _bash_spans(top, command, result):
    """The spans of a shell command of literal `cd`s joined by `&&`, then one reader or a numbered pipeline; none for
    any other, as its success does not prove each part ran."""
    # shortcut: each command starts in top; follow the tool's own folder when a `cd` is seen to last between its calls
    text = command
    while (script := unwrapped(text)) != text:
        text = script
    masked = QUOTED.sub(_unquoted, text)
    # without its `-c`, a shell's command keeps the words parse_commands would replace with its script's
    plain = parse_commands(re.sub(r"(?<=\s)-(?=l?c\b)", "\0", masked), top)
    if LOST.search(masked) or not {program(bare(c.words)) for c in plain} <= {"cd", *READERS}:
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
    try:
        words = shlex.split(command)
    except ValueError:
        return command
    script = shell_script_index(words)
    return words[script] if script is not None and script == len(words) - 1 else command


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
    """The supported reader command runs with its output shown; None for any other command, an unsettled file or a
    glob whose names' order, which is the shell's locale's, changes what is read."""
    words, folder = bare(command.words), command.folder
    name = program(words)
    if name not in READERS or command.writes or folder is None:
        return None
    args = words[len(name.split()):]
    inputs = _arguments(command.reads[-1:], folder, None)
    source = inputs[0] if len(inputs) == 1 else None
    found, other = (_parsed(name, _arguments(args, folder, key), source) for key in (None, _collated))
    if found is None or not _same_reading(found, other):
        return None
    paths = _operand_paths(found.paths, folder)
    return None if paths is None else found._replace(paths=paths)


def _arguments(words, folder, key):
    """The arguments the shell makes of words in folder, the names a glob matches sorted by key; one that it leaves
    unsettled ends in a NUL."""
    found = []
    for word in words:
        if word.known and not word.glob.startswith("~"):
            found += sorted(glob.glob(word.glob, root_dir=folder), key=key) or [word.text]
        else:
            found.append(f"{word.text}\0")
    return found


def _collated(name):
    """The key that sorts name as a locale does that compares letters and digits first, whatever their case."""
    return "".join(filter(str.isalnum, name.casefold())), name


def _same_reading(one, other):
    """Whether two parses of a command read the same; only sed counts lines through its files in their order."""
    return one == other or (None not in (one, other) and one.name != "sed" and one[:3] == other[:3]
                            and {*one.paths} == {*other.paths})


def _parsed(name, args, source):
    """The reader name runs with args, its paths as args spell them and `-` as source, the file its input is; None
    for an argument that is or may be an unsupported option."""
    shorts, longs = READERS[name]
    try:
        options, operands = gnu_getopt(args, shorts, longs.split())
    except GetoptError:
        return None
    names = {key for key, _ in options}
    scripted = name == "sed" or (name in SEARCHES and not names & {"-e", "--regexp"})
    files = operands[scripted:]
    # an operand that begins with an expansion may be any option; what a second `-` gets depends on the reader
    if any(x.endswith("\0") and x.startswith(("$", "`")) for x in operands) or files.count("-") > 1:
        return None
    # these search the folder, not their input
    given = None if name == "git grep" or names & {"-r", "-R", "--recursive"} else source
    return _Reader(name, options, "".join(operands[:scripted]), [given if x == "-" else x for x in files] or [given])


def _operand_paths(files, folder):
    """The paths files name from folder, None kept; None when one is unsettled or cannot be read."""
    named = [os.path.join(folder, x) for x in files if x is not None]
    if any(p.endswith("\0") for p in named):
        return None
    if any(os.path.realpath(p) != os.path.realpath(os.path.normpath(p)) for p in named):
        return None  # a `..` after a link
    if not all(os.access(p, os.R_OK) for p in named):
        return None
    return [None if x is None else os.path.normpath(os.path.join(folder, x)) for x in files]


def _tracked(top, files):
    """Those of files that git grep searches: the regular files of the index, no link and no untracked file."""
    rels = {p: os.path.relpath(p, top) for p in files}
    entries = Git(top, Runner()).output("--literal-pathspecs", "ls-files", "-s", "-z", "--", *rels.values())
    regular = {x.partition("\t")[2] for x in entries.split("\0") if x.startswith("100")}
    return [p for p in files if rels[p] in regular]


def _reader_spans(top, reader):
    files = [p for p in reader.paths if p is not None and _in_repository(top, p)]
    if reader.name in SEARCHES:
        return [(p, 1, 0) for p in (_tracked(top, files) if reader.name == "git grep" else files)]
    if reader.name == "sed":
        return _selected(reader, [(p, 1, math.inf) for p in takewhile(files.__contains__, reader.paths)])
    if reader.name in ("head", "tail"):
        return [*chain.from_iterable(_selected(reader, [(p, 1, math.inf)]) for p in files)]
    return [(p, 1, math.inf) for p in files]


def _numbered_spans(top, readers, output):
    """The spans of a pipeline that numbers a file's lines and then selects some: each selected line whose number its
    output shows, as the pipeline's exit is the last command's and does not tell that the first one ran."""
    first, last = readers if len(readers) == 2 else (None, None)
    if first is None or (first.name, first.options) not in NUMBERED or None in first.paths:
        return []
    by_bytes = any(key in ("-c", "--bytes") for key, _ in last.options)
    if len(first.paths) != 1 or last.name not in ("sed", "head", "tail") or last.paths != [None] or by_bytes:
        return []
    [path] = first.paths
    selected = [*chain.from_iterable(span(top, *x) for x in _reader_spans(top, last._replace(paths=[path])))]
    shown = sorted(set(map(int, re.findall(r"^ *(\d+)\t", output, re.MULTILINE))))
    return [(path, n, n) for n in shown if excerpted(os.path.relpath(path, top), n, selected)]


def _selected(reader, spans):
    """The spans that sed, head or tail prints of the text that spans make up in their order; of a count of bytes, only
    a whole file's is worked out."""
    by_bytes, count = _count(reader)
    if by_bytes:
        return [(p, *_byte_lines(p, reader.name, int(count))) if (first, last) == (1, math.inf) else (p, first, last)
                for p, first, last in spans if int(count)]
    pieces = []
    for path, first, last in spans:
        size = length(path)
        if size is None:
            break
        pieces.append((path, first, max(first - 1, min(last, size))))
    ranges = _picked(reader, sum(last - first + 1 for _, first, last in pieces))
    found, before = [], 0
    for path, first, last in pieces:
        found += [(path, first + max(1, low - before) - 1, min(last, first + high - before - 1)) for low, high in ranges]
        before += last - first + 1
    return [x for x in found if x[1] <= x[2]]


def _picked(reader, size):
    """The (first, last) line ranges that sed -n, head or tail prints of a text of size lines."""
    if reader.name == "sed":
        parts = [re.fullmatch(r"\s*(\d+)(?:,(\d+|\$))?p\s*", x) for x in reader.script.split(";")]
        if not reader.options or not all(parts):
            return []
        return [(int(m[1]), math.inf if m[2] == "$" else max(int(m[1]), int(m[2] or 0))) for m in parts]
    count = _count(reader)[1]
    n = int(count)
    if not n:
        return []
    if reader.name == "head":
        return [(1, n)]
    return [(n if count.startswith("+") else size - n + 1, math.inf)]


def _count(reader):
    """(whether bytes are counted, the count as written) of head or tail; "0" for a count that is not valid."""
    digits = "".join(key[1:] for key, _ in reader.options if key[1:].isdigit())
    counts = [(key in ("-c", "--bytes"), value) for key, value in reader.options if value]
    by_bytes, count = counts[-1] if counts else (False, digits or "10")
    pattern = r"\d+" if by_bytes else r"\+?\d+"
    return by_bytes, count if re.fullmatch(pattern, count) else "0"


def _byte_lines(path, name, n):
    """(first, last) line that the first n bytes of the file, or for tail the last n, touch."""
    with open(path, "rb") as f:
        data = f.read()
    start, end = (0, n) if name == "head" else (max(0, len(data) - n), len(data))
    shown = data[start:end]
    first = data[:start].count(b"\n") + 1
    return first, first - 1 + shown.count(b"\n") + (shown[-1:] not in (b"", b"\n"))


def outside(read, excerpts):
    path, a, z = read
    return sum(1 for n in range(a, z + 1) if not excerpted(path, n, excerpts))


def excerpted(path, n, excerpts):
    """Each of EXCERPTS is (path, first, last)."""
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
    at = 0
    while at < len(words):
        if re.match(r"[A-Za-z_]\w*=", words[at].text):
            at += 1
        elif words[at].text == "timeout" and any(LIMIT.fullmatch(w.text) for w in words[at + 1:at + 2]):
            at += 2
        else:
            break
    return words[at:]


def program(words: list[Word]) -> str:
    name = os.path.basename(words[0].text) if words else ""
    return "git grep" if name == "git" and [w.text for w in words[1:2]] == ["grep"] else name


def _use_tests(use):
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
    run = [w.text for w in bare(words)]
    name, rest = (os.path.basename(run[0]), run[1:]) if run else ("", [])
    if name in ("python", "python3"):
        return int(any(rest[i:i + 2] in (["-m", "pytest"], ["-m", "unittest"]) for i in range(len(rest))))
    return int(name in ("pytest", "py.test", "phpunit") or [name, *rest[:1]] in RUNS or [name, *rest[:2]] == ["npm", "run", "test"])
