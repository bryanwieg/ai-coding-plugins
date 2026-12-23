"""What a stage's check commands and Python sources say by their text alone."""

import ast
import itertools
import posixpath
import re
import shlex

SEPARATORS = frozenset("\n;&|(){}")
PREFIXES = {"!", "if", "elif", "then", "else", "while", "until", "do"}
READERS = {"cd", "echo", "printf", "true", ":", "test", "[", "[[", "grep", "rg", "ls", "find", "cat", "head", "tail", "wc",
           "diff", "mkdir", "rm", "cp", "mv", "touch", "git", "fi", "done", "exit"}


def runs_program(command: str) -> bool:
    """Whether command starts a program other than READERS. Which code that program runs is not judged: no reading of
    the text tells it for every language and test runner."""
    words = _words(command)
    if any("$(" in w or "`" in w for w in words):
        return True
    parts = [list(ws) for apart, ws in itertools.groupby(words, _separator) if not apart]
    names = [next(itertools.dropwhile(_prefix, part), "") for part in parts]
    return any(name and posixpath.basename(name) not in READERS for name in names)


def _words(command):
    lexer = shlex.shlex(command, posix=True, punctuation_chars="\n;&|(){}")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:  # a here-document's body may hold a lone quote
        return command.split()


def _separator(word):
    return bool(word) and SEPARATORS.issuperset(word)


def _prefix(word):
    return word in PREFIXES or re.match(r"[A-Za-z_]\w*=", word)


def python_imports(text: str) -> list[str]:
    try:
        nodes = list(ast.walk(ast.parse(text)))
    except (SyntaxError, ValueError):
        return []
    plain = itertools.chain.from_iterable(n.names for n in nodes if isinstance(n, ast.Import))
    froms = [n for n in nodes if isinstance(n, ast.ImportFrom) and n.module and not n.level]
    return [a.name for a in plain] + list(itertools.chain.from_iterable(map(_from_modules, froms)))


def _from_modules(node):
    """`from X import Y` names module X, or module X.Y when Y is a submodule."""
    return [node.module] + [f"{node.module}.{a.name}" for a in node.names if a.name != "*"]
