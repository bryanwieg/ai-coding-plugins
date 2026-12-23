"""Import targets for source discovery and stage checks."""

import ast
import itertools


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
