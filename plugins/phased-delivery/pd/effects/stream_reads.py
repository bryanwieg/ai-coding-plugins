"""What a call read beyond its inputs' excerpts and how often it ran tests, read from its stream.jsonl (scripts/stream_reads.py)."""

import json
import os
import re
import shlex

OPS = set(";&|<>()\n")
RUNS = (["go", "test"], ["npm", "test"], ["yarn", "test"], ["pnpm", "test"], ["cargo", "test"])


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
    here, reads, runs = top, [], 0
    for words, out_on in commands(command):
        if words[0] == "cd" and len(words) > 1:
            here = os.path.join(here, words[1])
        runs += tested(words)
        for path, a, z in [] if out_on else read_by(words):
            reads += span(top, os.path.join(here, path), a, z)
    return reads, runs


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
            try:
                event = json.loads(line)
            except ValueError:
                continue
            message = event.get("message") if isinstance(event, dict) and event.get("type") == "assistant" else None
            content = message.get("content") if isinstance(message, dict) else None
            yield from (b for b in content or [] if isinstance(b, dict) and b.get("type") == "tool_use")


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
    return [(key, first, size if last is None else min(last, size))]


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
    found, words, out_on, target = [], [], False, False
    for tok in tokens + [";"]:
        if set(tok) <= OPS and ("<" in tok or ">" in tok):
            fd = words.pop() if ">" in tok and words and words[-1].isdigit() else "1"
            out_on, target = out_on or (">" in tok and fd == "1"), True
        elif set(tok) <= OPS:
            if words:
                found.append((words, out_on or tok in ("|", "|&")))
            words, out_on, target = [], False, False
        elif target:
            target = False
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


def read_by(words):
    """(path, first, last or None for the file's last line) of each file a 'sed -n' range or a plain 'cat' prints."""
    if words[0] == "sed" and len(words) > 3 and words[1] == "-n":
        m = re.fullmatch(r"(\d+)(?:,(\d+|\$))?p", words[2])
        last = None if not m or m.group(2) == "$" else int(m.group(2) or m.group(1))
        return [(p, int(m.group(1)), last) for p in words[3:]] if m else []
    if words[0] == "cat" and not any(w.startswith("-") for w in words[1:]):
        return [(p, 1, None) for p in words[1:]]
    return []
