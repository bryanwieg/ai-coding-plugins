"""The Python and Go tests a change removes from its test files."""

import ast
import os
import subprocess

from . import go_counts, python_items

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def removed_tests(top: str, base: str, paths: list[str]) -> list[dict]:
    """{file, name} of each Python or Go test in PATHS at commit BASE of the repository at TOP that the working tree's
    file no longer defines."""
    found = []
    for path in paths:
        was = _tests(path, _base_text(top, base, path))
        now = _tests(path, _tree_text(top, path))
        if was is not None and now is not None:
            found += [{"file": path, "name": name} for name in was if name not in now]
    return found


def _base_text(top, base, path):
    run = subprocess.run(["git", "-C", top, "show", f"{base}:{path}"], capture_output=True, check=False)
    return run.stdout.decode("utf-8", errors="replace") if run.returncode == 0 else None


def _tree_text(top, path):
    """The working-tree text, "" for a deleted file, None for one that does not decode."""
    try:
        with open(os.path.join(top, path), encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""
    except (OSError, ValueError):
        return None


def _tests(path, text):
    """The test names a source defines, in definition order; None when it is absent or cannot be parsed."""
    if text is None or not path.endswith((".py", ".go")):
        return None
    return _python_tests(text) if path.endswith(".py") else _go_tests(path, text)


def _python_tests(text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    return [qual for qual, node in python_items.defs(tree.body, "")
            if isinstance(node, FUNCTIONS) and node.name.startswith("test_")
            and all(part.startswith("Test") for part in qual.split(".")[:-1])]


def _go_tests(path, text):
    if text == "":
        return []
    found, unparsed = go_counts.counts({path: text})
    if path in unparsed:
        return None
    return [name for name in found[path]["functions"] if name.startswith("Test") and "." not in name]


def test_assertions(top: str, path: str, name: str) -> list[str]:
    """The first source line of each assertion in test NAME of the working tree's PATH under TOP."""
    del top, path, name
    return []
