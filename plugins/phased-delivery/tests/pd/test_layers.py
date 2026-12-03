import ast
import importlib.util
from pathlib import Path
import subprocess

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGIN / "scripts"
# D1: lowest first; a module imports only its own layer or lower ones. The package root holds no layer's code.
LAYERS = {"data": 1, "rules": 2, "measure": 2, "effects": 3, "render": 4, "services": 5, "cli": 6}
LEGACY = "pd/effects/legacy.py"
MOCK_RETURNS = {"return", "return None", "return {}", "return []", "return ()"}


def old_scripts(scripts):
    """The module names and file names of the old Python scripts."""
    files = {p.name for p in scripts.glob("*.py")}
    return {Path(f).stem.replace("-", "_") for f in files}, files


def module_name(rel):
    parts = list(rel.with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def layer(name):
    """The layer of module name, 0 for the package root, None for a module outside pd or in no layer."""
    parts = name.split(".")
    if parts[0] != "pd":
        return None
    return 0 if len(parts) == 1 else LAYERS.get(parts[1])


def imported(tree, name, is_package):
    """The modules, or module.attribute names, an import in tree names; relative ones resolved against name."""
    package = name.split(".") if is_package else name.split(".")[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = ".".join(package[:len(package) - node.level + 1] + ([node.module] if node.module else [])) \
                if node.level else node.module
            yield from (f"{base}.{a.name}" for a in node.names)


def script_strings(tree, files):
    """The string constants that name an old Python script; shell scripts such as shell-log.sh are not old scripts."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
            if text in files or text.endswith(tuple("/" + f for f in files)):
                yield text


def violations(root, scripts):
    """Every import rule a module under root/pd breaks, as 'path: problem'."""
    modules, files = old_scripts(scripts)
    out = []
    for path in sorted((root / "pd").rglob("*.py")):
        rel = path.relative_to(root)
        name = module_name(rel)
        own = layer(name)
        if own is None:
            out.append(f"{rel.as_posix()}: in no layer")
            continue
        tree = ast.parse(path.read_text(), str(path))
        legacy = rel.as_posix() == LEGACY
        for target in imported(tree, name, path.name == "__init__.py"):
            if target.split(".")[0] == "pd" and (layer(target) is None or layer(target) > own):
                out.append(f"{rel.as_posix()}: imports {target} from a higher layer")
            elif target.split(".")[0] in modules and not legacy:
                out.append(f"{rel.as_posix()}: imports old script {target}")
        if not legacy:
            out += [f"{rel.as_posix()}: names old script {text!r}" for text in script_strings(tree, files)]
    return out


def write(root, files):
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)


def test_layers_and_legacy(tmp_path):
    assert violations(PLUGIN, SCRIPTS) == []

    write(tmp_path / "scripts", {"plan-check.py": "", "plan_render.py": ""})
    write(tmp_path, {
        "pd/__init__.py": "",
        "pd/data/files.py": "import json\nfrom pd.rules import verdicts\n",
        "pd/rules/verdicts.py": "from pd.data import files\nfrom ..measure import counts\nimport plan_render\n",
        "pd/measure/counts.py": "from . import verdicts\n",
        "pd/render/text.py": "from ..services import gate\nP = 'scripts/plan-check.py'\n",
        "pd/effects/legacy.py": "import plan_render\nP = 'plan-check.py'\n",
        "pd/effects/git.py": "from pd.effects import legacy\nimport importlib\nS = ('x', 'plan-check.py')\n",
        "pd/effects/models.py": "import os\nL = os.path.join('p', 'scripts', 'shell-log.sh')\nB = 'scripts/claude-build.sh'\n",
        "pd/cli/run.py": "from pd.services import gate\nfrom pd import data\n",
        "pd/services/gate.py": "from pd import cli\n",
        "pd/extra/thing.py": "",
    })
    assert violations(tmp_path, tmp_path / "scripts") == [
        "pd/data/files.py: imports pd.rules.verdicts from a higher layer",
        "pd/effects/git.py: names old script 'plan-check.py'",
        "pd/extra/thing.py: in no layer",
        "pd/render/text.py: imports pd.services.gate from a higher layer",
        "pd/render/text.py: names old script 'scripts/plan-check.py'",
        "pd/rules/verdicts.py: imports old script plan_render",
        "pd/services/gate.py: imports pd.cli from a higher layer",
    ]


def load_audit():
    spec = importlib.util.spec_from_file_location("audit", SCRIPTS / "audit.py")
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    return audit


def mock(function):
    """True when the body, past its docstring, is empty, returns an empty literal or raises NotImplementedError."""
    body = [s for s in function.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    return not body or len(body) == 1 and (ast.unparse(body[0]) in MOCK_RETURNS or isinstance(body[0], ast.Raise)
                                            and "NotImplementedError" in ast.unparse(body[0]))


def mocks(top, file):
    tree = ast.parse((Path(top) / file).read_text())
    return {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and mock(n)}


def test_audit_clean(monkeypatch):
    audit = load_audit()
    top = subprocess.run(["git", "-C", str(PLUGIN), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                         check=True).stdout.strip()
    prefix = (PLUGIN / "pd").relative_to(Path(top).resolve()).as_posix() + "/"
    every = audit.listed
    # Measuring the whole repository takes seconds; pd's own files are what this test holds to the audit.
    monkeypatch.setattr(audit, "listed", lambda t: [p for p in every(t) if p.startswith(prefix)])
    result = audit.measure_all(top, audit.practice_settings.load_settings(top, None))
    assert result["not_measured"] == []
    # As the gate does for a scaffold stage: a mock body ignores its parameters until an internals stage fills it.
    assert [f for f in result["findings"] if f["level"] in ("high", "medium")
            and not (f["metric"] == "unused_param" and f["name"] in mocks(top, f["file"]))] == []
