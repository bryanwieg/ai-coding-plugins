"""The repository behind a plan's citations: cited code as it is now or at a base, and its measured counts."""

import ast
import itertools
import os
import re
from pathlib import PurePosixPath

from pd.data.plan import is_test
from pd.effects.system import Git
from pd.measure import BODY_METRICS, METRICS, allowed, go_counts, python_parsed, read_text
from pd.rules.citations import WHERE, located
from pd.rules.stage_checks import problem

GO_IMPORTS = re.compile(r'^import\s*(?:\(([^)]*)\)|("[^"]+"))', re.MULTILINE)
GO_MODULE = re.compile(r"^module\s+(\S+)", re.MULTILINE)
TEXT_MAX = 1_000_000  # bytes of a file a citation is looked for in; a larger one is no source or document
BINARY_BLOCK = 8000  # bytes at a file's start in which a NUL byte marks it binary, as git decides it
TYPE_NAME = re.compile(r"\b[A-Z]\w*")  # a capitalized name in a contract shape: maybe a repository type
GO_SHAPE = re.compile(r"\s*func\b")
PYTHON_LEAD = re.compile(r"\s*(?:(?:async\s+)?def\s+)?(?:\w+\.)*")  # what a shape may hold before a function's own name


def excerpt(git: Git, base: str | None, where: str, shows: str) -> tuple[str, int, int, list[str]] | None:
    """(path, first line, last line, the file's lines) of a citation as the file is now, or None when not found."""
    m = WHERE.fullmatch(where.strip().strip("`"))
    lines = _text_lines(os.path.join(git.top, m.group(1)))
    if lines is None:
        return None
    lo, hi = int(m.group(2)), int(m.group(3) or m.group(2))
    return located(m.group(1), lo, hi, lines, lambda: _base_lines(git, base, m.group(1)), shows)


def _text_lines(full):
    """The file's lines; None when it is missing, over TEXT_MAX bytes or binary (a NUL byte in its first block)."""
    try:
        with open(full, "rb") as f:
            data = f.read(TEXT_MAX + 1)
    except OSError:
        return None
    if len(data) > TEXT_MAX or b"\0" in data[:BINARY_BLOCK]:
        return None
    return data.decode(errors="replace").splitlines()


def _base_lines(git, base, path):
    """The file's lines at base; none when it is not there or there is no base."""
    text = git.show(base, path) if base else None
    return [] if text is None else text.splitlines()


def relocated(git: Git, base: str | None, where: str, shows: str,
              paths: list[str]) -> tuple[str, int, int, list[str], str | None] | None:
    """excerpt's in the cited file, paths or the tracked files of its directory, else at base, with the base it was found at; or None."""
    m = WHERE.fullmatch(where.strip().strip("`"))
    path, lo, hi = m.group(1), m.group(2), m.group(3) or m.group(2)
    folder = os.path.dirname(path)
    # only tracked siblings: an untracked or ignored file beside the cited one may be an archive or build output
    near = {p for p in git.tracked() if os.path.dirname(p) == folder}
    others = sorted(p for p in (set(paths) | near) - {path} if WHERE.fullmatch(f"{p}:1"))
    now = next(filter(None, (excerpt(git, base, f"{p}:{lo}-{hi}", shows) for p in [path] + others)), None)
    if now:
        return (*now, None)
    then = located(path, int(lo), int(hi), _base_lines(git, base, path), list, shows) if base else None
    return then and (*then, base)


def counts(top: str, paths: list[str]) -> dict[str, dict]:
    """The measured counts of each of paths under top: its Python and Go files that parse; the others left out."""
    python, _ = python_parsed([p for p in paths if p.endswith(".py")], lambda p: read_text(os.path.join(top, p)))
    texts = {p: _read(top, p) for p in paths if p.endswith(".go")}
    go, _ = go_counts.counts({p: t for p, t in texts.items() if t})
    return {**python, **go}


def _read(top, path):
    """The file's text, or None when it is missing or does not decode."""
    try:
        return read_text(os.path.join(top, path))
    except (OSError, ValueError):
        return None


def imported(top: str, path: str) -> list[str]:
    """The repository files, less test files, of the modules a Python or Go file imports."""
    text = _read(top, path) or ""
    if path.endswith(".go"):
        candidates = list(itertools.chain.from_iterable(listed(top, d) for d in _go_import_dirs(top, text)))
    else:
        stems = [m.replace(".", "/") for m in _python_imports(text)]
        modules = [f"{s}.py" for s in stems] + [f"{s}/__init__.py" for s in stems]
        # packages may sit under a subdirectory of the repository, so every ancestor of the file is a candidate root
        roots = itertools.product(map(str, PurePosixPath(path).parents), modules)
        candidates = [os.path.join(root, m) for root, m in roots]
    found = {os.path.normpath(c) for c in candidates if os.path.isfile(os.path.join(top, c)) and not is_test(c)}
    return sorted(found)


def listed(top: str, directory: str) -> list[str]:
    """The Python and Go files of a repository directory, less test files."""
    full = os.path.join(top, directory)
    names = sorted(os.listdir(full)) if os.path.isdir(full) else []
    found = [os.path.join(directory, n) for n in names if n.endswith((".py", ".go"))]
    return [p for p in found if not is_test(p)]


def _python_imports(text):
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


def _go_import_dirs(top, text):
    # shortcut: only the repository root's go.mod resolves imports; upgrade when a target nests Go modules
    module = GO_MODULE.search(_read(top, "go.mod") or "")
    blocks = (block + one for block, one in GO_IMPORTS.findall(text))
    found = itertools.chain.from_iterable(re.findall(r'"([^"]+)"', b) for b in blocks)
    return [q[len(module.group(1)) + 1:] for q in found if module and q.startswith(module.group(1) + "/")]


def over_limit_problems(sid: str, s: dict, git: Git) -> list[dict]:
    """A warning for each value of stage sid's edit files past s["limits"] that its allow does not cover, and a cite
    error for each allow entry whose citation is not found."""
    brief = s["brief"]
    allow = brief.get("allow", [])
    edits = sorted({f["path"] for f in brief["files"] if f["action"] == "edit" and not is_test(f["path"])
                    and os.path.isfile(os.path.join(git.top, f["path"]))})
    over = [f for f in _over_limits(git.top, edits, s["limits"]) if not allowed(f, allow)]
    rows = [problem(s["file"], f"{sid}/files", "over-limit",
                    f"{f['file']}{':' + f['name'] if f['name'] else ''} {f['metric']} {f['value']}/{f['limit']} "
                    "before the stage") for f in over]
    return rows + [problem(s["file"], f"{sid}/allow/{i}", "cite",
                           f"{a['cites']['where']} (shows {a['cites']['shows']!r}) is not found")
                   for i, a in enumerate(allow) if not _cited(git, a["cites"])]


def params_problems(file: str, where: str, owner: dict, top: str, limit: int) -> list[dict]:
    """An error for each function contract a plan phase or stage brief provides with more inputs than limit, unless a
    file it lists already holds that function with as many or its allow covers them."""
    # n inputs need n - 1 commas: the check spares most Go shapes a compiler run
    planned = [(c["name"], _inputs(c["shape"])) for c in owner.get("provides", [])
               if c["kind"] == "function" and c["shape"].count(",") >= limit]
    over = [(name, inputs) for name, inputs in planned if inputs > limit]
    if not over:
        return []
    paths = sorted({f["path"] for f in owner.get("files", []) if f["action"] in ("create", "edit")})
    found = counts(top, [p for p in paths if os.path.isfile(os.path.join(top, p))])
    built = [(q.rsplit(".", 1)[-1], f["params"])
             for q, f in itertools.chain.from_iterable(c["functions"].items() for c in found.values())]
    values = [{"file": p, "metric": "params"} for p in paths]
    return [problem(file, where, "params", f"{name}: {inputs} inputs > {limit} (limits.params)") for name, inputs in over
            if not any(q == name.rsplit(".", 1)[-1] and n >= inputs for q, n in built)
            and not any(allowed({**v, "name": name, "value": inputs}, owner.get("allow", [])) for v in values)]


def _inputs(shape):
    """The measured parameter count of the signature a contract shape starts with; 0 when none is readable."""
    go = GO_SHAPE.match(shape) is not None
    text = shape.strip() if go else "def " + PYTHON_LEAD.sub("", shape, count=1)
    # the first closing parenthesis that completes a signature ends the parameter list; one inside it does not parse
    measured = (_signature_params(text[:m.end()], go) for m in re.finditer(r"\)", text))
    return next((n for n in measured if n is not None), 0)


def _signature_params(signature, go):
    """The parameter count of signature given an empty body, or None when it does not parse."""
    if go:
        found, _ = go_counts.counts({"shape.go": f"package p\n{signature} {{}}"})
    else:
        found, _ = python_parsed(["shape.py"], lambda _: f"{signature}: pass")
    functions = next((c["functions"] for c in found.values()), {})
    return next((f["params"] for f in functions.values()), None)


def _over_limits(top, paths, limits):
    """{file, name, metric, value, limit} of each value of the paths' files, functions and module and class bodies
    past its limit."""
    values = itertools.chain.from_iterable(_file_values(p, c) for p, c in counts(top, paths).items())
    return [{**v, "limit": limits[v["metric"]]} for v in values if v["value"] > limits[v["metric"]]]


def _file_values(path, found):
    functions = [{"file": path, "name": q, "metric": m, "value": f[m]}
                 for (q, f), m in itertools.product(found["functions"].items(), METRICS)]
    bodies = [{"file": path, "name": q, "metric": m, "value": b[m]}
              for (q, b), m in itertools.product(found.get("bodies", {}).items(), BODY_METRICS)]
    return [{"file": path, "name": "", "metric": "file_lines", "value": found["lines"]}] + functions + bodies


def _cited(git, cites):
    # base HEAD: only the citation as the file is now matters; outside a git repository excerpt reads it alone
    return bool(WHERE.fullmatch(cites["where"].strip().strip("`"))) \
        and excerpt(git, "HEAD", cites["where"], cites["shows"]) is not None


def unlisted_types(plan: dict, stages: dict, git: Git) -> list[dict]:
    """A warning for each type a contract shape names that a non-test file of the repository defines, when plan.json
    existing neither names it nor holds a path in its file and no stage lists that file: the gate lets a stage
    import only the modules the plan names."""
    named = {e["name"] for e in plan["existing"]}
    listed = {e["path"].split(":")[0] for e in plan["existing"]}
    for s in stages.values():
        named |= {c["name"] for c in s["brief"].get("provides", [])}
        listed |= {f["path"] for f in s["brief"]["files"]}
    for ph in plan["phases"]:
        named |= {c["name"] for c in ph.get("provides", [])}
    wanted = []
    for file, c in _shaped(plan, stages):
        wanted += [(file, c["name"], t) for t in dict.fromkeys(TYPE_NAME.findall(c["shape"])) if t not in named]
    defined = _type_files(git, sorted({t for _, _, t in wanted}))
    return [problem(file, name, "existing-type", f"{name}: its shape names {t}, defined in {defined[t][0]}; list {t} "
                                                 "in plan.json existing so a stage may import its module")
            for file, name, t in wanted if defined.get(t) and not set(defined[t]) & listed]


def _shaped(plan, stages):
    """(the file that lists it, contract) of each contract plan.json's phases or the stages provide."""
    found = []
    for ph in plan["phases"]:
        found += [("plan.json", c) for c in ph.get("provides", [])]
    for s in stages.values():
        found += [(s["file"], c) for c in s["brief"].get("provides", [])]
    return found


def _type_files(git, names):
    """{name: the non-test tracked .py and .go files that define a class or type of that name}."""
    if not names:
        return {}
    alt = "|".join(names)
    end = "([^A-Za-z0-9_]|$)"
    r = git.runner.run(["git", "-C", git.top, "grep", "-I", "-E", "-e", f"^[[:space:]]*class ({alt}){end}",
                        "-e", f"^type ({alt}){end}", "--", "*.py", "*.go"], git.top)
    found = {}
    for line in r.out.splitlines():  # path:text; git grep exits 1 when nothing matches
        path, text = line.split(":", 1)
        name = re.match(r"\s*(?:class|type)\s+(\w+)", text).group(1)
        if not is_test(path):
            found.setdefault(name, []).append(path)
    return found
