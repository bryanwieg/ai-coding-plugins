import ast
import os
import re
import stat
import subprocess
import symtable
from collections import Counter

from pd.data.plan import is_test

from . import go_counts, python_items

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
GO_FAILS = re.compile(r"\.(?:Errorf?|Fatalf?|Fail|FailNow)\(")
FIXTURE_SCOPES = {"function", "class", "module", "package", "session"}


def altered_test_files(top: str, base: str, paths: list[str]) -> list[dict]:
    found = []
    for path in paths:
        why = _alteration(top, base, path)
        if why:
            found.append({"file": path, "why": why})
    return found


def _alteration(top, base, path):
    if not path.endswith(".py") or not is_test(path):
        return "Path is outside the Python test files"
    try:
        was = _fixture_tree(_base_source(top, base, path))
        now = _fixture_tree(_working_source(top, path))
    except (OSError, subprocess.CalledProcessError):
        return "Cannot read test source in the base or working tree"
    except (SyntaxError, UnicodeError, RecursionError, MemoryError):
        return "Cannot decode or parse test source in the base or working tree"
    except ValueError as error:
        return str(error)
    return "Syntax tree changed beyond fixture scopes" if was != now else None


def _base_source(top, base, path):
    git = ["git", "-C", top]
    listed = subprocess.run([*git, "--literal-pathspecs", "ls-tree", "-z", "--full-tree", "--end-of-options",
                             base, "--", path], capture_output=True, check=True).stdout
    entry, _, name = listed.partition(b"\t")
    if name != os.fsencode(path) + b"\0" or not entry.startswith((b"100644 blob ", b"100755 blob ")):
        raise ValueError("Base path is missing or is not a regular file")
    return subprocess.run([*git, "cat-file", "blob", entry.split()[-1]], capture_output=True, check=True).stdout


def _working_source(top, path):
    full = os.path.join(os.path.realpath(top), path)
    folder = os.path.dirname(full)
    if os.path.realpath(folder) != folder or not stat.S_ISREG(os.lstat(full).st_mode):
        raise ValueError("Working path is not a regular file or is reached through a symlink")
    with open(full, "rb") as source:
        return source.read()


def _fixture_tree(source):
    tree = ast.parse(source)
    imports = _fixture_imports(tree, symtable.symtable(source, "<test source>", "exec"))
    for node in ast.walk(tree):
        if isinstance(node, FUNCTIONS):
            node.decorator_list = [_without_scope(decorator, imports) for decorator in node.decorator_list]
    return ast.dump(tree)


def _fixture_imports(tree, symbols):
    nodes = list(ast.walk(tree))
    imports = [node for node in nodes if isinstance(node, (ast.Import, ast.ImportFrom))]
    bound = Counter(_import_name(alias) for alias in _import_aliases(imports))
    if bound["*"]:
        return {}
    shadowed = _shadowed_names(symbols)
    replaced = any(isinstance(node, ast.Attribute) and node.attr == "fixture"
                   and isinstance(node.ctx, (ast.Store, ast.Del)) for node in nodes)
    return {name: origin for name, origin in _pytest_imports(tree.body).items()
            if bound[name] == 1 and name not in shadowed and not replaced}


def _import_aliases(imports):
    for node in imports:
        yield from node.names


def _import_name(alias):
    return alias.asname or alias.name.split(".", 1)[0]


def _pytest_imports(statements):
    found = {}
    for node in statements:
        if isinstance(node, ast.Import):
            found.update({_import_name(alias): ("pytest", node.lineno) for alias in node.names
                          if alias.name == "pytest"})
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "pytest":
            found.update({_import_name(alias): ("fixture", node.lineno) for alias in node.names
                          if alias.name == "fixture"})
    return found


def _shadowed_names(symbols):
    # A binding anywhere in the file makes the module import insufficient to prove the decorator's origin.
    names = {symbol.get_name() for symbol in symbols.get_symbols()
             if symbol.is_assigned() or symbol.is_parameter()}
    for child in symbols.get_children():
        names.update(_shadowed_names(child))
    return names


def _without_scope(decorator, imports):
    if not isinstance(decorator, ast.Call) or not _is_fixture(decorator.func, imports):
        return decorator
    scopes = [kw for kw in decorator.keywords if kw.arg == "scope"]
    if scopes and (len(scopes) != 1 or not _literal_scope(scopes[0].value)):
        return decorator
    keywords = [kw for kw in decorator.keywords if kw not in scopes]
    if not decorator.args and not keywords:
        return decorator.func
    return ast.Call(func=decorator.func, args=decorator.args, keywords=keywords)


def _is_fixture(expr, imports):
    match expr:
        case ast.Name(id=name):
            expected = "fixture"
        case ast.Attribute(value=ast.Name(id=name), attr="fixture"):
            expected = "pytest"
        case _:
            return False
    origin, line = imports.get(name, (None, 0))
    return origin == expected and line < expr.lineno


def _literal_scope(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in FIXTURE_SCOPES


def removed_tests(top: str, base: str, paths: list[str]) -> list[dict]:
    """{file, name} of each Python or Go test in PATHS at commit BASE of the repository at TOP that the working tree's
    file no longer defines."""
    return [{"file": t["file"], "name": t["name"]} for t in changed_tests(top, base, paths) if t["change"] == "removed"]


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
    """None when the source is absent or cannot be parsed."""
    if text is None or not path.endswith((".py", ".go")):
        return None
    return _python_tests(text) if path.endswith(".py") else _go_tests(path, text)


def _bodies(path, text):
    """Each test name mapped to its body; None as for _tests."""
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
