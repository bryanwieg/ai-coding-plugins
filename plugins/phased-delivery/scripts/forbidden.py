"""Forbidden findings of a change: added lines matching a helper's forbid pattern outside its own files."""

import fnmatch
import importlib.util
import itertools
import os
import re

_spec = importlib.util.spec_from_file_location("duplicates", os.path.join(os.path.dirname(__file__), "duplicates.py"))
duplicates = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(duplicates)
# Leftmost-first matching makes a quote inside a comment, or a comment mark inside a string, part of that match.
MASKS = {".py": re.compile(r'#[^\n]*|"""(?:\\.|[^\\])*?"""|\'\'\'(?:\\.|[^\\])*?\'\'\''
                           r'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.S),
         ".go": re.compile(r'//[^\n]*|/\*.*?\*/|`[^`]*`|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', re.S)}


def forbidden_findings(top, paths, helpers, base_text):
    """A high forbidden finding for each added line of the paths' text files that matches a helper's forbid,
    outside the helper's interface file and exempt globs; Python and Go comments and strings never match.
    base_text(path) is the path's text at the base, None when the base has no such file."""
    texts = {p: t for p, t in ((p, duplicates.text_of(os.path.join(top, p))) for p in paths) if t is not None}
    return list(itertools.chain.from_iterable(file_findings(p, t, base_text(p), helpers) for p, t in texts.items()))


def file_findings(path, text, base, helpers):
    lines = code_of(path, text).splitlines()
    added = sorted(duplicates.added_lines(base or "", text))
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
