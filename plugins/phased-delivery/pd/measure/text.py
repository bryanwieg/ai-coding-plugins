"""Text findings of a change: duplicates, runs of added lines whose normalized text matches another place, and
forbidden lines, added lines matching a helper's forbid pattern outside its own files."""

import collections
import difflib
import fnmatch
import itertools
import keyword
import os
import re

DUPLICATE = 6
TOKEN = re.compile(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|\$?[A-Za-z_]\w*|\d[\w.]*|\S")
IMPORT_LINE = re.compile(r"\s*(from\s+\S+\s+)?import\s")
BRACKETS = set("()[]{},;: ")


# data and document formats repeat keys and phrases by nature (generated JSON, lock files, prose); not code
DATA = (".json", ".md", ".txt", ".csv", ".yaml", ".yml", ".lock")


def duplicate_findings(top, paths, listed, base_text):
    """Duplicate findings of the paths' runs of 6 or more added significant lines whose normalized text matches
    another place in the listed files: low up to 9 lines, medium from 10. base_text(path) is the path's text at the
    base, None when the base has no such file."""
    texts = {p: t for p, t in ((p, text_of(os.path.join(top, p))) for p in listed if not p.endswith(DATA))
             if t is not None}
    lines = {p: significant_lines(t) for p, t in texts.items()}
    bases = {p: base_text(p) for p in paths if p in texts}
    added = {p: added_lines(b or "", texts[p]) for p, b in bases.items()}
    index = collections.defaultdict(list)
    for p, seq in lines.items():
        for i in range(len(seq) - DUPLICATE + 1):
            index[window(seq, i)].append((p, i))
    runs = itertools.chain.from_iterable(((p, *r) for r in duplicate_runs(p, added, lines, index)) for p in added)
    return [{"kind": "duplicate", "file": p, "line": lines[p][i][0], "name": "", "edited": bases[p] is not None,
             "metric": "duplicate_lines", "value": n, "limit": DUPLICATE, "level": "low" if n < 10 else "medium",
             "detail": f"same as {mp}:{lines[mp][mi][0]}"} for p, i, n, (mp, mi) in runs]


def text_of(path):
    """The file's text; None when it is no file, holds a NUL byte or is not UTF-8."""
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        data = f.read()
    try:
        return None if b"\0" in data else data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def significant_lines(text):
    """(line number, normalized text) of the text's lines holding more than brackets, separators and blanks, imports
    left out."""
    shaped = ((n, normalized(line)) for n, line in enumerate(text.splitlines(), 1) if not IMPORT_LINE.match(line))
    return [(n, s) for n, s in shaped if set(s) - BRACKETS]


def normalized(line):
    """The line's tokens joined by spaces, each literal as L and each name but a keyword, a called name or an
    attribute as _."""
    tokens = TOKEN.findall(line)
    return " ".join(token_shape(tokens, k) for k in range(len(tokens)))


def token_shape(tokens, k):
    t = tokens[k]
    if t[0] in "\"'" or t[0].isdigit():
        return "L"
    if not (t[0].isalpha() or t[0] in "_$") or keyword.iskeyword(t):
        return t
    called = tokens[k + 1:k + 2] == ["("]
    attribute = tokens[k - 1:k] == ["."] or tokens[max(k - 2, 0):k] == ["-", ">"]
    return t if called or attribute else "_"


def added_lines(old, new):
    """The line numbers of new's lines that no line of old matches."""
    ops = difflib.SequenceMatcher(None, old.splitlines(), new.splitlines(), autojunk=False).get_opcodes()
    return set(itertools.chain.from_iterable(range(j1 + 1, j2 + 1) for tag, _, _, j1, j2 in ops if tag != "equal"))


def window(seq, i):
    return tuple(s for _, s in seq[i:i + DUPLICATE])


def duplicate_runs(path, added, lines, index):
    """(start, length, (path, start)) of path's longest runs of added significant lines matching another place, first
    lines first; an added place after the run is left to report it."""
    seq = lines[path]
    is_added = [n in added[path] for n, _ in seq]
    found, i = [], 0
    while i <= len(seq) - DUPLICATE:
        fresh = all(is_added[i:i + DUPLICATE])
        matches = [m for m in index[window(seq, i)] if other_place(path, i, m, added, lines)] if fresh else []
        best = max(((match_length(path, i, m, lines, is_added), m) for m in matches), default=None)
        found = found + [(i, *best)] if best else found
        i += best[0] if best else 1
    return found


def other_place(path, i, place, added, lines):
    """Whether place, a (path, start) of the window at path's start i, lies 6 or more lines apart from it and is no
    added run after it."""
    mp, mi = place
    if mp == path and abs(mi - i) < DUPLICATE:
        return False
    return not (place > (path, i) and lines[mp][mi][0] in added.get(mp, ()))


def match_length(path, i, place, lines, is_added):
    """How many significant lines from path's start i on are added and equal place's, the two copies kept apart."""
    mp, mi = place
    mine = lines[path][:mi] if mp == path and mi > i else lines[path]
    theirs = lines[mp][:i] if mp == path and mi < i else lines[mp]
    return next(n for n in itertools.count(DUPLICATE) if i + n >= len(mine) or mi + n >= len(theirs)
                or not is_added[i + n] or mine[i + n][1] != theirs[mi + n][1])


# Leftmost-first matching makes a quote inside a comment, or a comment mark inside a string, part of that match.
MASKS = {".py": re.compile(r'#[^\n]*|"""(?:\\.|[^\\])*?"""|\'\'\'(?:\\.|[^\\])*?\'\'\''
                           r'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.DOTALL),
         ".go": re.compile(r'//[^\n]*|/\*.*?\*/|`[^`]*`|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.DOTALL)}


def forbidden_findings(top, paths, helpers, base_text):
    """A high forbidden finding for each added line of the paths' text files that matches a helper's forbid,
    outside the helper's interface file and exempt globs; Python and Go comments and strings never match.
    base_text(path) is the path's text at the base, None when the base has no such file."""
    texts = {p: t for p, t in ((p, text_of(os.path.join(top, p))) for p in paths) if t is not None}
    return list(itertools.chain.from_iterable(file_findings(p, t, base_text(p), helpers) for p, t in texts.items()))


def file_findings(path, text, base, helpers):
    lines = code_of(path, text).splitlines()
    added = sorted(added_lines(base or "", text))
    hits = [(h, n, matched(h["forbid"], lines[n - 1]))
            for h, n in itertools.product([h for h in helpers if not skipped(path, h)], added)]
    return [{"kind": "forbidden", "file": path, "line": n, "name": h["name"], "metric": "forbid", "value": 1,
             "limit": 0, "level": "high", "edited": base is not None, "detail": f"matches {rule}: {h['rules']}"}
            for h, n, rule in hits if rule]


def skipped(path, helper):
    """Whether the path is the helper's interface file or matches one of its exempt globs."""
    own = [helper["interface"]["where"].split(":")[0]] if "interface" in helper else []
    return any(fnmatch.fnmatch(path, g) for g in own + helper.get("exempt", []))


def code_of(path, text):
    """The text with Python or Go comments and strings blanked; every break str.splitlines makes is kept, so
    the line numbers of text and of the result agree. Other text is returned as is."""
    mask = MASKS.get(os.path.splitext(path)[1])
    return mask.sub(lambda m: re.sub(r"[^\n\r\v\f\x1c-\x1e\x85\u2028\u2029]", " ", m.group()), text) if mask else text


def matched(forbid, line):
    """The first forbid pattern the line matches, None without one."""
    return next((r for r in forbid if re.search(r, line)), None)
