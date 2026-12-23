"""What a call read beyond its inputs' excerpts and how often it ran tests, read from its stream.jsonl (scripts/stream_reads.py)."""

import os
import re
import shlex
from collections.abc import Iterator
from itertools import chain

from pd.data.files import json_object
from pd.effects.commands import blocks

OPS = set(";&|<>()\n")
RUNS = (["go", "test"], ["npm", "test"], ["yarn", "test"], ["pnpm", "test"], ["cargo", "test"])


SEARCH_VALUES = {
    "rg": ("ABCEGMTdefgjmrt",
           ("after-context before-context context encoding max-columns type-not max-depth regexp file glob threads "
            "max-count replace type color colors sort sortr engine pre pre-glob type-add type-clear ignore-file "
            "max-filesize iglob in in0 field-match-separator field-context-separator path-separator context-separator "
            "dfa-size-limit regex-size-limit max-bytes glob-not generate hostname-bin hyperlink-format")),
    "grep": ("ABCDdefm", ("after-context before-context context devices directories regexp file max-count label "
                          "binary-files include exclude exclude-from exclude-dir group-separator")),
    "git-grep": ("ABCefm", "after-context before-context context regexp file max-count max-depth threads"),
}


def opened_files(top: str, stream: str) -> list[str]:
    """The repository files the completed tool uses of the stream file read."""
    found = chain.from_iterable(_use_files(top, b) for b in completed_uses(stream))
    return list(dict.fromkeys(found))


def completed_uses(stream: str) -> Iterator[dict]:
    """The tool_use blocks of the stream whose tool_result is not is_error."""
    yield from tool_uses(stream)  # shortcut: passes every use through, until 04.3 matches results


def _use_files(top, use):
    args = use.get("input") or {}
    if use.get("name") == "Read":
        paths = [args.get("file_path", "")]
        return _existing(top, top, paths)
    if use.get("name") != "Bash":
        return []
    here, found = top, []
    for words, _, inputs in commands(args.get("command", "")):
        run = bare(words)
        if run and run[0] == "cd" and len(run) > 1:
            here = os.path.join(here, run[1])
        found.extend(_existing(top, here, [*_operands(run), *inputs]))
    return list(dict.fromkeys(found))


def _existing(top, here, paths):
    found = [os.path.normpath(os.path.join(here, p)) for p in paths if p]
    rel = [os.path.relpath(p, top) for p in found if os.path.isfile(p)]
    return [p for p in rel if p != ".." and not p.startswith("../")]


def _operands(words):
    if not words:
        return []
    name = os.path.basename(words[0])
    if name == "git" and "grep" in words[1:]:
        words = words[words.index("grep", 1):]
        name = "git-grep"
    if name not in SEARCH_VALUES:
        return [w for w in words[1:] if not w.startswith("-")]
    return _search_operands(name, words[1:])


def _search_operands(name, words):
    shorts, longs = SEARCH_VALUES[name]
    operands, pattern, skip, ended = [], False, False, False
    for word in words:
        if skip:
            skip = False
        elif word == "--" and not ended:
            ended = True
        elif not ended and word.startswith("-") and word != "-":
            option, skip = _search_option(word, shorts, longs)
            pattern |= option in ("e", "f", "regexp", "file") or (name == "rg" and word == "--files")
        elif not pattern and not ended:
            pattern = True
        else:
            operands.append(word)
    return operands


def _search_option(word, shorts, longs):
    if word.startswith("--"):
        key, separator, _ = word[2:].partition("=")
        return key, key in longs.split() and not separator
    index = next((i for i, char in enumerate(word[1:], 1) if char in shorts), 0)
    return (word[index], index == len(word) - 1) if index else ("", False)


def measures(top, out):
    """{beyond_pack, test_runs} of the call whose folder is OUT, from its stream.jsonl; {} without one."""
    stream = os.path.join(out, "stream.jsonl")
    if not os.path.isfile(stream):
        return {}
    with open(os.path.join(out, "inputs.md")) as f:
        excerpts = [(p, int(a), int(b)) for p, a, b in re.findall(r"^### (.+):(\d+)-(\d+)$", f.read(), re.MULTILINE)]
    reads, runs = [], 0
    for b in tool_uses(stream):
        more, ran = tool_reads(top, b)
        reads, runs = reads + more, runs + ran
    return {"beyond_pack": sum(outside(r, excerpts) for r in reads), "test_runs": runs}


def tool_reads(top, b):
    """([(path, first, last)] of lines read, tests run) of the tool use B."""
    args = b.get("input") or {}
    if b.get("name") == "Read" and args.get("file_path"):
        return file_read(top, args), 0
    if b.get("name") == "Bash" and args.get("command"):
        return bash_reads(top, args["command"])
    return [], 0


def file_read(top, args):
    path, first, limit = os.path.join(top, args["file_path"]), int(args.get("offset") or 1), args.get("limit")
    if limit or length(path) is not None:
        return span(top, path, first, first + int(limit or 2000) - 1)
    return []


def bash_reads(top, command):
    """([(path, first, last)] of lines a shell command printed, tests it ran); a 'cd' moves where paths start."""
    here, reads, runs, piped = top, [], 0, []
    for words, out_on, _ in commands(command):
        words = bare(words)
        if not words:
            continue
        if words[0] == "cd" and len(words) > 1:
            here = os.path.join(here, words[1])
        runs += tested(words)
        found = read_by(words, piped) if not out_on else []
        piped = read_by(words) if out_on == "pipe" and not piped and words[0] in ("cat", "nl") else []
        for path, a, z in found:
            reads += _read_span(top, os.path.join(here, path), (a, z))
    return reads, runs


def _read_span(top, path, bounds):
    a, z = bounds
    if z in ("head", "tail"):
        size = length(path)
        if size is None:
            return []
        n = int(a)
        first = max(1, n if a.startswith("+") else size - n + 1)
        a, z = (1, n) if z == "head" else (first, size)
    return span(top, path, a, z)


def outside(read, excerpts):
    """The count of the lines of READ (path, first, last) in no excerpt."""
    path, a, z = read
    return sum(1 for n in range(a, z + 1) if not excerpted(path, n, excerpts))


def excerpted(path, n, excerpts):
    """Whether line N of PATH is in an excerpt (path, first, last)."""
    return any(p == path and x <= n <= y for p, x, y in excerpts)


def tool_uses(stream):
    """The tool_use blocks of the stream's assistant events, a subagent's included."""
    with open(stream) as f:
        for line in f:
            event = json_object(line)
            if event and event.get("type") == "assistant":
                yield from (b for b in blocks(event) if b.get("type") == "tool_use")


def length(path):
    try:
        with open(path, "rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return None


def span(top, path, first, last):
    """[(path, first, last)] of lines read, the path repository-relative when inside it and LAST clipped to the
    file's length when it can be read; LAST None is the file's last line, so nothing for a file not readable."""
    full, size = os.path.normpath(path), length(path)
    rel = os.path.relpath(full, top)
    key = full if rel == ".." or rel.startswith("../") else rel
    if size is None:
        return [] if last is None else [(key, first, last)]
    end = size if last is None else min(last, size)
    return [(key, first, end)] if first <= end else []


def commands(text):
    """The simple commands of a shell command: (words, whether its output is piped on or redirected with '>')."""
    # shortcut: a heredoc's body is lexed as commands, and one that does not lex counts nothing; parse heredocs
    # if builders' Bash calls are miscounted
    lex = shlex.shlex(text, posix=True, punctuation_chars="".join(OPS))
    lex.whitespace, lex.whitespace_split = " \t\r", True
    try:
        tokens = list(lex)
    except ValueError:
        return []
    found, words, out_on, target, inputs = [], [], "", "", []
    for tok in tokens + [";"]:
        if set(tok) <= OPS and ("<" in tok or ">" in tok):
            fd = words.pop() if ">" in tok and words and words[-1].isdigit() else "1"
            out_on, target = out_on or ("redirect" if ">" in tok and fd == "1" else ""), tok
        elif set(tok) <= OPS:
            if words:
                found.append((words, out_on or ("pipe" if tok.rstrip("\n") in ("|", "|&") else ""), inputs))
            words, out_on, target, inputs = [], "", "", []
        elif target:
            if "<" in target:
                inputs.append(tok)
            target = ""
        else:
            words = words + [tok]
    return found


def bare(words):
    """The words after leading VAR=value assignments and 'timeout N'."""
    if words and re.match(r"[A-Za-z_]\w*=", words[0]):
        return bare(words[1:])
    return bare(words[2:]) if words[:1] == ["timeout"] else words


def tested(words):
    """1 when the simple command runs tests, else 0."""
    run = bare(words)
    name, rest = (os.path.basename(run[0]), run[1:]) if run else ("", [])
    if name in ("python", "python3"):
        return int(any(rest[i:i + 2] in (["-m", "pytest"], ["-m", "unittest"]) for i in range(len(rest))))
    return int(name in ("pytest", "py.test", "phpunit") or [name, *rest[:1]] in RUNS or [name, *rest[:2]] == ["npm", "run", "test"])


def read_by(words, piped=()):
    """(path, first, last or None for the file's last line) of each file a 'sed -n' range or a plain 'cat' prints."""
    if piped and (len(piped) != 1 or words[0] not in ("sed", "head", "tail")):
        return []
    if words[0] == "sed" and len(words) > 2 and words[1] == "-n":
        m = re.fullmatch(r"(\d+)(?:,(\d+|\$))?p", words[2])
        last = None if not m or m.group(2) == "$" else int(m.group(2) or m.group(1))
        paths = words[3:] if not piped else []
        if piped and len(words) == 3:
            paths = [p[0] for p in piped]
        return [(p, int(m.group(1)), last) for p in paths] if m else []
    if words[0] in ("head", "tail"):
        return _ends(words, piped)
    if words[0] == "nl" and words[1:2] == ["-ba"]:
        words = ["nl", *words[2:]]
    if words[0] in ("cat", "nl") and not any(w.startswith("-") for w in words[1:]):
        return [(p, 1, None) for p in words[1:]]
    return []


def _ends(words, piped):
    args, count = words[1:], "10"
    if args and args[0] == "-n":
        if len(args) < 2:
            return []
        count, args = args[1], args[2:]
    elif args and args[0].startswith("-"):
        count, args = args[0][2:] if args[0].startswith("-n") else args[0][1:], args[1:]
    if not re.fullmatch(r"\+?\d+", count) or any(p.startswith("-") for p in args):
        return []
    if piped:
        args = [piped[0][0]] if not args else []
    return [(p, count, words[0]) for p in args]
