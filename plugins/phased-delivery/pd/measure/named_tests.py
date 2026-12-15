"""The Python and Go tests a change removes from its test files."""

import ast
import os
import re
import subprocess

from . import go_counts, python_items

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
GO_FAILS = re.compile(r"\.(?:Errorf?|Fatalf?|Fail|FailNow)\(")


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


def changed_tests(top: str, base: str, paths: list[str]) -> list[dict]:
    """{file, name, change} of each Python or Go test in PATHS that the working tree's file changed or removed since
    commit BASE of the repository at TOP."""
    found = []
    for path in paths:
        was = _bodies(path, _base_text(top, base, path))
        now = _bodies(path, _tree_text(top, path))
        if was is None or now is None:
            continue
        found += [{"file": path, "name": name, "change": "removed" if name not in now else "changed"}
                  for name, body in was.items() if name not in now or now[name] != body]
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


def _bodies(path, text):
    """Each test name a source defines mapped to its body, in definition order; None as for _tests."""
    if _tests(path, text) is None:
        return None
    if path.endswith(".py"):
        return {qual: ast.dump(node) for qual, node in _python_test_nodes(ast.parse(text))}
    if text == "":
        return {}
    found, _ = go_counts.counts({path: text})
    return {name: found[path]["functions"][name]["body"] for name in _go_tests(path, text)}


def _python_test_nodes(tree):
    return [(qual, node) for qual, node in python_items.defs(tree.body, "")
            if isinstance(node, FUNCTIONS) and node.name.startswith("test_")
            and all(part.startswith("Test") for part in qual.split(".")[:-1])]


def _python_tests(text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    return [qual for qual, _ in _python_test_nodes(tree)]


def _go_tests(path, text):
    if text == "":
        return []
    found, unparsed = go_counts.counts({path: text})
    if path in unparsed:
        return None
    return [name for name in found[path]["functions"] if name.startswith("Test") and "." not in name]


def test_assertions(top: str, path: str, name: str) -> list[str]:
    """The first source line of each assertion in test NAME of the working tree's PATH under TOP."""
    text = _tree_text(top, path)
    if not text or not path.endswith((".py", ".go")):
        return []
    found = _python_assertions(text, name) if path.endswith(".py") else _go_assertions(path, text, name)
    lines = text.splitlines()
    return [lines[i - 1].strip() for i in found]


def _python_assertions(text, name):
    """The line numbers of the assertions of Python test NAME, in source order."""
    if name not in (_python_tests(text) or []):
        return []
    test = dict(python_items.defs(ast.parse(text).body, ""))[name]
    return sorted({node.lineno for node in ast.walk(test) if _is_assertion(node)})


def _is_assertion(node):
    if isinstance(node, (ast.With, ast.AsyncWith)):
        return any(_is_raises(item.context_expr) for item in node.items)
    return isinstance(node, ast.Assert) or (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                                            and node.func.attr.startswith("assert"))


def _is_raises(expr):
    return (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute) and expr.func.attr == "raises"
            and isinstance(expr.func.value, ast.Name) and expr.func.value.id == "pytest")


def _go_assertions(path, text, name):
    """The line numbers within Go test NAME that call a failing method of its testing value, in source order."""
    if not name.startswith("Test") or "." in name:
        return []
    found, _ = go_counts.counts({path: text})
    test = found.get(path, {}).get("functions", {}).get(name)
    if test is None:
        return []
    lines = text.splitlines()
    return [i for i in range(test["line"], test["end"] + 1) if GO_FAILS.search(lines[i - 1])]
