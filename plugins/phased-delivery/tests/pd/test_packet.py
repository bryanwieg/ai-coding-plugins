"""O3: --packet, --pack and --relocate of python3 -m pd.cli.plan_check do what plan-check.py's do."""

import copy
import inspect
import shutil
import subprocess
import sys

from pd.services.pack import pack
from pd.services.packet import packet, relocate
from test_pd_plan_check import OLD_SCRIPT, OTHER_MODES, SHIMS, arguments, old_tests

PHASE_DIR = "plan/01-rate-limit"


def packet_scenarios(module):
    """(name, function, arguments) of each packet, pack or relocate test of module that starts a script."""
    functions = {n: f for n, f in vars(module).items() if inspect.isfunction(f) and f.__module__ == module.__name__}
    starters = [f"{n}(" for n, f in functions.items() if "subprocess" in inspect.getsource(f)] + ["subprocess"]
    named = {n: inspect.getsource(f) for n, f in functions.items() if n.startswith("test_")}
    return [(n, functions[n], args) for n, source in named.items()
            if any(w in source for w in starters) and any(w in source for w in OTHER_MODES)
            for args in arguments(functions[n])]


def test_old_packet_scenarios(tmp_path, monkeypatch):
    plan_tests = old_tests("test_plan_check")
    monkeypatch.setattr(plan_tests, "SCRIPT", SHIMS / "plan-check.py")
    monkeypatch.setattr(plan_tests.plan_check, "packet", packet)
    monkeypatch.setattr(plan_tests.plan_check, "pack", pack)
    failed = []
    for i, (name, f, args) in enumerate(packet_scenarios(plan_tests)):
        (tmp_path / str(i)).mkdir()
        try:
            f(tmp_path / str(i), **args)
        except Exception as e:  # every scenario runs, so the report names each that fails
            failed.append(f"{name} {sorted(args.items())[:1]}: {e!r}"[:400])
    assert failed == []


def moved_repo(plan_tests, root):
    """The old tests' plan citing login in a repository whose later commit moves login down; the base commit."""
    files = copy.deepcopy(plan_tests.FILES)
    plan_tests.brief(files, "01.2")["context"]["code_read"] = [
        {"where": "app/views.py:1-2", "shows": "def login", "fact": "the view"}]
    root.mkdir()
    plan_tests.run(root, files)
    git, base = plan_tests.commit_base(root)
    (root / "app" / "views.py").write_text("import os\n\n\n\n\n\ndef login():\n    return render()\n")
    subprocess.run(git + ["commit", "-qam", "move login"], check=True)
    return base


def outputs(script, root, base):
    """The packet, pack and relocate runs' exit, stdout and stderr, and the stage files after --relocate."""
    runs = [subprocess.run([sys.executable, str(script), str(root / "plan"), "--repo", str(root), *args],
                           capture_output=True, text=True)
            for args in (["--packet", "01.2"], ["--packet", "09.9"], ["--pack", "01.2"],
                         ["--pack", "01.2", "--base", base], ["--relocate", "01", "--base", base])]
    stages = {f.name: f.read_text() for f in sorted((root / PHASE_DIR).glob("01.*.json"))}
    return [(p.returncode, p.stdout, p.stderr) for p in runs], stages


def test_same_packet_text(tmp_path, monkeypatch):
    plan_tests = old_tests("test_plan_check")
    monkeypatch.setattr(plan_tests, "SCRIPT", OLD_SCRIPT)
    base = moved_repo(plan_tests, tmp_path / "repo")
    shutil.copytree(tmp_path / "repo", tmp_path / "old")
    shutil.copytree(tmp_path / "repo", tmp_path / "pd")
    assert outputs(SHIMS / "plan-check.py", tmp_path / "pd", base) == outputs(OLD_SCRIPT, tmp_path / "old", base)


def test_packet_and_relocate(tmp_path, monkeypatch):
    plan_tests = old_tests("test_plan_check")
    monkeypatch.setattr(plan_tests, "SCRIPT", OLD_SCRIPT)
    base = moved_repo(plan_tests, tmp_path / "old")
    shutil.copytree(tmp_path / "old", tmp_path / "pd")
    old = [subprocess.run([sys.executable, str(OLD_SCRIPT), str(tmp_path / "old" / "plan"), "--repo",
                           str(tmp_path / "old"), *args], capture_output=True, text=True, check=True).stdout
           for args in (["--packet", "01.2"], ["--relocate", "01", "--base", base])]
    root = tmp_path / "pd"
    # the packet runs first, as relocation rewrites the citation the packet shows
    assert packet(str(root / "plan"), "01.2", str(root)) == old[0]
    assert relocate(str(root / "plan"), "01", str(root), base) == (0, old[1].splitlines(), [])
    assert "01.2: app/views.py:1-2 -> " in old[1]
    assert (root / PHASE_DIR / "01.2.json").read_text() == (tmp_path / "old" / PHASE_DIR / "01.2.json").read_text()


def test_pack_relative_repo(tmp_path, monkeypatch):
    plan_tests = old_tests("test_plan_check")
    monkeypatch.setattr(plan_tests, "SCRIPT", OLD_SCRIPT)
    root = tmp_path / "repo"
    base = moved_repo(plan_tests, root)
    whole = pack(str(root / "plan"), ["01.2"], str(root), base)
    monkeypatch.chdir(tmp_path)
    # Git runs `git -C top` with cwd top, so a relative top other than "." would be applied twice
    assert pack(str(root / "plan"), ["01.2"], "repo", base) == whole
