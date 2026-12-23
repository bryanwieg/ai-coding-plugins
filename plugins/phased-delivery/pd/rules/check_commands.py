"""Import targets for source discovery and stage checks."""

import ast
import itertools
import posixpath
import re
import shlex

HEREDOC = re.compile(
    r"""(?<!<)<<(?P<tabs>-?)[ \t]*(?P<quote>['"]?)(?P<end>[\w.-]+)(?P=quote)(?=[ \t;\n]|$)"""
    r"(?P<tail>[^\n]*)\n(?P<body>.*?)^[\t]*(?P=end)$",
    re.MULTILINE | re.DOTALL,
)
SEPARATORS = frozenset("\n;&|()")
PYTHON = re.compile(r"python(?:\d+(?:\.\d+)?)?")


def direct_check_covers(checks: list[str], paths: list[str]) -> bool:
    """Match command targets against changed modules and their containing folders."""
    targets = set(itertools.chain.from_iterable(map(_targets, checks)))
    return any(targets.intersection(_module_suffixes(path)) for path in paths)


def _module_suffixes(path):
    module, _ = posixpath.splitext(path)
    parts = module.split("/")
    for suffix in range(len(parts)):
        yield "/".join(parts[suffix:])
        if suffix < len(parts) - 1:
            yield "/".join(parts[suffix:-1])


def _heredoc_arg(match):
    body = match["body"]
    if match["tabs"]:
        body = "\n".join(line.lstrip("\t") for line in body.splitlines())
    return f"<< {shlex.quote(body)}{match['tail']}"


def _words(command):
    # shortcut: literal here-document delimiters and arguments, use a shell parser in this layer if checks need expansions.
    source = HEREDOC.sub(_heredoc_arg, command)
    lexer = shlex.shlex(source, posix=True, punctuation_chars="\n;&|()<>")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        return source.split()


def _separator(word):
    return bool(word) and SEPARATORS.issuperset(word)


def _targets(command):
    for separator, words in itertools.groupby(_words(command), _separator):
        if not separator:
            yield from _command_targets(list(words))


def _command_targets(words):
    args = iter(itertools.dropwhile(lambda word: "=" in word, words))
    executable = next(args, "")
    if posixpath.basename(executable) in {"cd", "echo", "printf", "test", "["}:
        return
    python = PYTHON.fullmatch(posixpath.basename(executable))
    yield from _qualified_target(executable)
    for arg in args:
        if python and arg in {"-c", "<<", "<<-"}:
            yield from (name.replace(".", "/") for name in python_imports(next(args, "")))
            break
        if arg.startswith(("<", ">")) or arg in {"-k", "-run"}:
            next(args, None)
        else:
            yield from _qualified_target(arg)


def _qualified_target(word):
    if word.startswith(("-", "/")) or not re.fullmatch(r"(?:\./|\.\./)*[\w-]+(?:[./][\w-]+)*/?", word):
        return []
    if "/" in word:
        return [posixpath.normpath(word).lstrip("./")]
    return [word.replace(".", "/")] if "." in word else []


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
