"""Residue and boundary items of a Python source, and the definitions and defaulted parameters they share
with pd.measure."""

import ast
import io
import itertools
import re
import textwrap
import tokenize

EXITS = (ast.Return, ast.Raise, ast.Continue, ast.Break)
RESIDUE_NAME = re.compile(r"(^|_)(old|legacy|deprecated|v\d+)(_|$)", re.IGNORECASE)
CHANGE_NOTE = re.compile(r"\b(previously|used to|no longer|now uses)\b", re.IGNORECASE)
DEFINITIONS = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
ASSIGNMENTS = (ast.Assign, ast.AnnAssign)


def defs(nodes, prefix):
    """(qualname, node) of the module's and classes' classes and functions; a nested function belongs to its
    parent."""
    for n in nodes:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield prefix + n.name, n
        if isinstance(n, ast.ClassDef):
            yield from defs(n.body, f"{prefix}{n.name}.")


def bodies(tree):
    """[(`<module>` | class qualname, line, statements)] of the module and its classes: each body's statements
    but its docstring, imports and definitions; its assignments stay for the branches inside them."""
    classes = [(q, c.lineno, c) for q, c in defs(tree.body, "") if isinstance(c, ast.ClassDef)]
    return [(q, line, [s for s in node.body[undocumented(node):] if not isinstance(s, DEFINITIONS)])
            for q, line, node in [("<module>", 1, tree), *classes]]


def undocumented(node):
    """The index of the first statement of node's body after its docstring."""
    return 0 if ast.get_docstring(node, clean=False) is None else 1


def default_params(f):
    """{name: index among a call's positional arguments, None for keyword-only} of f's defaulted parameters."""
    a = f.args
    positional = a.posonlyargs + a.args
    first = len(positional) - len(a.defaults)
    skip = [x.arg for x in positional[:1]] in (["self"], ["cls"])
    return {**{x.arg: i - skip for i, x in enumerate(positional) if i >= first},
            **{x.arg: None for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None}}


def residue(tree, text, names):
    """(rule, qualname, detail, line) of the source's residue; the first three identify it apart from its line.
    names are the source's bindings."""
    functions = [(q, f) for q, f in defs(tree.body, "") if not isinstance(f, ast.ClassDef)]
    aliases = [("alias", n.targets[0].id, "", n.lineno) for n in tree.body
               if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
               and isinstance(n.value, ast.Name) and n.value.id in names]
    old_names = [("old_name", q, "", n.lineno) for q, n in defs(tree.body, "") if RESIDUE_NAME.search(n.name)]
    return (list(itertools.chain.from_iterable(function_residue(q, f) for q, f in functions))
            + comment_residue(text, functions) + aliases + old_names)


def boundary(tree):
    """(rule, qualname, detail, line) of the source's imports, detail the module with a dot per relative level, and
    of its use of another module's `_` names by import or as an attribute of an imported name, detail module.name."""
    functions = [(q, f) for q, f in defs(tree.body, "") if not isinstance(f, ast.ClassDef)]
    nodes = list(ast.walk(tree))
    imports = [n for n in nodes if isinstance(n, (ast.Import, ast.ImportFrom))]
    bound = set(itertools.chain.from_iterable((a.asname or a.name.split(".")[0] for a in n.names) for n in imports))
    modules = itertools.chain.from_iterable(
        [("import", a.name, n) for a in n.names] if isinstance(n, ast.Import)
        else [("import", "." * n.level + (n.module or ""), n)] for n in imports)
    names = itertools.chain.from_iterable(
        (("private_import", f"{'.' * n.level}{n.module or ''}.{a.name}", n) for a in n.names if is_private(a.name))
        for n in imports if isinstance(n, ast.ImportFrom))
    attributes = [("private_attribute", f"{n.value.id}.{n.attr}", n) for n in nodes
                  if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in bound
                  and is_private(n.attr)]
    return [(rule, scope_of(functions, n.lineno), detail, n.lineno)
            for rule, detail, n in itertools.chain(modules, names, attributes)]


def is_private(name):
    return name.startswith("_") and not name.endswith("__")


def function_residue(qual, f):
    """Residue items of one function, its nested functions included; an unused parameter only of a module-level
    undecorated function."""
    nodes = list(ast.walk(f))
    loaded = {n.id for n in nodes if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Store)}
    declared = set(itertools.chain.from_iterable(n.names for n in nodes if isinstance(n, (ast.Global, ast.Nonlocal))))
    stored = {t.id: t.lineno for t in sorted(assigned(nodes), key=lambda t: t.lineno, reverse=True)}
    a = f.args
    params = [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg] if x]
    plain = "." not in qual and not f.decorator_list
    return ([("unused_local", qual, name, line) for name, line in stored.items()
             if name not in loaded | declared and not name.startswith("_")]
            + [("unreachable", qual, ast.dump(s), s.lineno) for s in unreachable(nodes)]
            + [("unused_default", qual, p, f.lineno) for p in default_params(f)]
            + [("unused_param", qual, p, f.lineno) for p in params if plain and p not in loaded and p[0] != "_"]
            + ([("forwarding", qual, "", f.lineno)] if not f.decorator_list and forwards(f, params) else []))


def assigned(nodes):
    """The Name targets of the nodes' assignments; a tuple's names and an except's name are not among them."""
    targets = itertools.chain.from_iterable(
        n.targets if isinstance(n, ast.Assign) else [n.target] for n in nodes
        if isinstance(n, (ast.Assign, ast.NamedExpr)) or (isinstance(n, ast.AnnAssign) and n.value is not None))
    return [t for t in targets if isinstance(t, ast.Name)]


def unreachable(nodes):
    """The first statement after a return, raise, continue or break in each of the nodes' blocks, and each
    `if False:`."""
    blocks = itertools.chain.from_iterable(
        [getattr(n, field, None) for field in ("body", "orelse", "finalbody")] for n in nodes)
    after = [next((b[i] for i in range(1, len(b)) if isinstance(b[i - 1], EXITS)), None)
             for b in blocks if isinstance(b, list)]
    never = [n for n in nodes if isinstance(n, ast.If) and isinstance(n.test, ast.Constant) and n.test.value is False]
    return [s for s in after if s] + never


def forwards(f, params):
    """Whether f's whole body passes its parameters, and only them, to one call."""
    body = f.body[1:] if ast.get_docstring(f) is not None else f.body
    if len(body) != 1 or not isinstance(body[0], (ast.Return, ast.Expr)) or not isinstance(body[0].value, ast.Call):
        return False
    call = body[0].value
    passed = [x.value if isinstance(x, ast.Starred) else x for x in call.args] + [k.value for k in call.keywords]
    return all(isinstance(x, ast.Name) for x in passed) and sorted(x.id for x in passed) == sorted(params)


def comment_residue(text, functions):
    """Commented-out code, the first of two consecutive comment lines that together parse to a call or an
    assignment in each run, and change notes; functions are the source's (qualname, node)."""
    comments = [(t.start[0], t.string, t.line.lstrip().startswith("#"))
                for t in tokenize.generate_tokens(io.StringIO(text).readline) if t.type == tokenize.COMMENT]
    alone = {line: string for line, string, whole in comments if whole}
    code = {line for line in alone if line + 1 in alone and is_code([alone[line], alone[line + 1]])}
    return ([("commented_code", scope_of(functions, line), alone[line] + alone[line + 1], line)
             for line in sorted(code) if line - 1 not in code]
            + [("change_comment", scope_of(functions, line), string, line)
               for line, string, _ in comments if CHANGE_NOTE.search(string)])


def is_code(comments):
    """Whether the comments, '#' removed and dedented, parse to a call or an assignment."""
    try:
        tree = ast.parse(textwrap.dedent("\n".join(c[1:] for c in comments)))
    except SyntaxError:
        return False
    return any(isinstance(n, (ast.Call, ast.Assign, ast.AugAssign))
               or (isinstance(n, ast.AnnAssign) and n.value is not None) for n in ast.walk(tree))


def scope_of(functions, line):
    """The qualname of the function holding line, "" outside every function."""
    return next((q for q, f in functions if f.lineno <= line <= f.end_lineno), "")
