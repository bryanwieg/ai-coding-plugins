import ast
from pathlib import Path
import subprocess

from pd.data.plan import read_plan_files
from pd.data.settings import load_settings
from pd.measure import SCAFFOLD_FINDINGS, SCAFFOLD_KINDS
from pd.services import audit as audit_service

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGIN / "scripts"
# D1: lowest first; a module imports only its own layer or lower ones. The package root holds no layer's code.
LAYERS = {"data": 1, "rules": 2, "measure": 2, "effects": 3, "render": 4, "services": 5, "cli": 6}
# the one old-script name pd keeps: a plugin snapshot from before the cutover resumes its phase with its old driver
FALLBACK = ("pd/cli/run_phase.py", "run-phase.py")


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
        for target in imported(tree, name, path.name == "__init__.py"):
            if target.split(".")[0] == "pd" and (layer(target) is None or layer(target) > own):
                out.append(f"{rel.as_posix()}: imports {target} from a higher layer")
            elif target.split(".")[0] in modules:
                out.append(f"{rel.as_posix()}: imports old script {target}")
        out += [f"{rel.as_posix()}: names old script {text!r}" for text in script_strings(tree, files)
                if (rel.as_posix(), text) != FALLBACK]
    return out


def write(root, files):
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)


def test_layers_and_legacy(tmp_path):
    assert violations(PLUGIN, SCRIPTS) == []

    write(tmp_path / "scripts", {"plan-check.py": "", "plan_render.py": "", "run-phase.py": ""})
    write(tmp_path, {
        "pd/__init__.py": "",
        "pd/data/files.py": "import json\nfrom pd.rules import verdicts\n",
        "pd/rules/verdicts.py": "from pd.data import files\nfrom ..measure import counts\nimport plan_render\n",
        "pd/measure/counts.py": "from . import verdicts\n",
        "pd/render/text.py": "from ..services import gate\nP = 'scripts/plan-check.py'\n",
        "pd/effects/legacy.py": "import plan_render\nP = 'plan-check.py'\n",
        "pd/effects/git.py": "from pd.effects import legacy\nimport importlib\nS = ('x', 'plan-check.py')\n",
        "pd/effects/models.py": "import os\nL = os.path.join('p', 'scripts', 'shell-log.sh')\nB = 'scripts/claude-build.sh'\n",
        "pd/cli/run.py": "from pd.services import gate\nfrom pd import data\nR = 'run-phase.py'\n",
        "pd/cli/run_phase.py": "R = 'run-phase.py'\nP = 'plan-check.py'\n",
        "pd/services/gate.py": "from pd import cli\n",
        "pd/extra/thing.py": "",
    })
    assert violations(tmp_path, tmp_path / "scripts") == [
        "pd/cli/run.py: names old script 'run-phase.py'",
        "pd/cli/run_phase.py: names old script 'plan-check.py'",
        "pd/data/files.py: imports pd.rules.verdicts from a higher layer",
        "pd/effects/git.py: names old script 'plan-check.py'",
        "pd/effects/legacy.py: imports old script plan_render",
        "pd/effects/legacy.py: names old script 'plan-check.py'",
        "pd/extra/thing.py: in no layer",
        "pd/render/text.py: imports pd.services.gate from a higher layer",
        "pd/render/text.py: names old script 'scripts/plan-check.py'",
        "pd/rules/verdicts.py: imports old script plan_render",
        "pd/services/gate.py: imports pd.cli from a higher layer",
    ]


def test_audit_clean(monkeypatch):
    top = subprocess.run(["git", "-C", str(PLUGIN), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                         check=True).stdout.strip()
    prefix = (PLUGIN / "pd").relative_to(Path(top).resolve()).as_posix() + "/"
    every = audit_service._listed
    # Measuring the whole repository takes seconds; pd's own files are what this test holds to the audit.
    monkeypatch.setattr(audit_service, "_listed", lambda t: [p for p in every(t) if p.startswith(prefix)])
    result = audit_service.audit(top, load_settings(top, None), 0, None)
    stubs = scaffold_files(Path(top))
    assert result["not_measured"] == []
    assert [f for f in result["findings"] if f["level"] in ("high", "medium")
            and not (f["file"] in stubs and (f["kind"], f["metric"]) in SCAFFOLD_FINDINGS)] == []


def scaffold_files(top):
    """The files a built scaffold stage edits in a phase not yet built, in the plans under .ai-scratchpad/plans: the
    stage gate lets their stubs through until the phase's later stages fill them in, as this test does meanwhile."""
    found = set()
    for plan in top.glob(".ai-scratchpad/plans/*/plan.json"):
        try:
            _, phases = read_plan_files(str(plan.parent))
        except (OSError, ValueError, KeyError):  # a plan not yet outlined has no phase files to read
            continue
        found |= {f["path"] for _, phase, stages in phases if not phase.get("record", {}).get("built")
                  for s in stages.values() if s["brief"].get("kind") in SCAFFOLD_KINDS and s["record"].get("commit")
                  for f in s["brief"]["files"]}
    return found


def test_scripts_hold_entry_points_only():
    entry = {f"{n}.py" for n in ("run-phase", "run-plan", "build-check", "plan-check", "select-models", "plan-mode",
                                 "assess-run", "audit", "usage_gate", "claude-usage")}
    kept = {"pd_command.py", "shell-log.sh", "stage-stats.sh", "codex-build.sh", "codex-usage.py"}
    held = {p.name for p in SCRIPTS.iterdir() if p.name != "__pycache__"}
    assert held - entry - kept == set()
    assert (entry | kept) - held == set()
    assert not (PLUGIN / "routing-table.json").exists()
    assert not (PLUGIN.parents[1] / ".github" / "workflows" / "model-report.yml").exists()


LOADERS = {"spec_from_file_location", "run_path", "syspath_prepend", "insert"}


def script_loads(source):
    """The loader calls in source, as 'name:line', with an argument whose text, or whose bare name's module-level
    assignment, holds 'scripts'; sys.path.insert counts, other .insert calls do not."""
    tree = ast.parse(source)
    assigned = {}
    for n in tree.body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    assigned[t.id] = ast.unparse(n.value)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if name not in LOADERS or (name == "insert" and ast.unparse(node.func) != "sys.path.insert"):
            continue
        args = node.args + [k.value for k in node.keywords]
        parts = [ast.unparse(a) for a in args]
        names = [n.id for n in ast.walk(ast.Tuple(elts=args)) if isinstance(n, ast.Name)]
        if any("scripts" in text.lower() for text in parts + [assigned.get(n, "") for n in names]):
            found.append(f"{name}:{node.lineno}")
    return found


def test_tests_load_no_old_script():
    bare = "import importlib.util as u\nOLD = SCRIPTS / 'x.py'\nu.spec_from_file_location('x', OLD)\n"
    assert script_loads(bare) == ["spec_from_file_location:3"]
    assert script_loads("import sys\nsys.path.insert(0, 'a/Scripts')\nxs.insert(0, 'scripts')\n") == ["insert:2"]
    listed = subprocess.run(["git", "-C", str(PLUGIN), "ls-files", "--cached", "--others", "--exclude-standard",
                             "--", "tests"], capture_output=True, text=True, check=True).stdout.split()
    files = [f for f in listed if f.endswith(".py")]
    assert files
    loading = {f: found for f in files if (found := script_loads((PLUGIN / f).read_text()))}
    assert loading == {}
