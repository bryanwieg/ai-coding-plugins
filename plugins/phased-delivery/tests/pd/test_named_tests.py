"""removed_tests: the Python and Go tests a change removes from test files, in real git repositories."""

import os
import shutil
import subprocess

import pytest

from types import SimpleNamespace

from pd import measure
from pd.measure import removed_tests
from pd.services.inputs import changed_tests_lines

GO = pytest.mark.skipif(shutil.which("go") is None, reason="go not found")
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def write(root, files):
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)


def repo(root, base):
    """A repository under root of one commit holding base; returns the commit."""
    write(root, base)
    env = {**os.environ, **GIT_ENV}
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "base"]):
        subprocess.run(["git", "-C", str(root), *args], env=env, capture_output=True, check=True)
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], env=env, capture_output=True, text=True,
                          check=True).stdout.strip()


PY_BASE = """def helper():
    pass


def test_a():
    pass


def test_b():
    pass


class TestX:
    def test_m(self):
        pass

    def test_n(self):
        pass

    def helper(self):
        pass


class Other:
    def test_k(self):
        pass
"""
PY_KEPT = """def test_a():
    pass


def test_c():
    pass


class TestX:
    def test_n(self):
        pass
"""


def test_removed_python_tests(tmp_path):
    base = repo(tmp_path, {"t/test_one.py": PY_BASE, "t/test_gone.py": "def test_g():\n    pass\n\n\ndef helper():\n    pass\n",
                           "t/test_kept.py": PY_BASE})
    write(tmp_path, {"t/test_one.py": PY_KEPT})
    (tmp_path / "t/test_gone.py").unlink()
    found = removed_tests(str(tmp_path), base, ["t/test_one.py", "t/test_gone.py", "t/test_kept.py"])
    assert found == [{"file": "t/test_one.py", "name": "test_b"}, {"file": "t/test_one.py", "name": "TestX.test_m"},
                     {"file": "t/test_gone.py", "name": "test_g"}]


GO_BASE = """package p

import "testing"

func helper() {}

func TestA(t *testing.T) {}

func TestB(t *testing.T) {}
"""


@GO
def test_removed_go_tests(tmp_path):
    base = repo(tmp_path, {"p/a_test.go": GO_BASE, "p/b_test.go": GO_BASE})
    write(tmp_path, {"p/a_test.go": 'package p\n\nimport "testing"\n\nfunc TestA(t *testing.T) {}\n'})
    (tmp_path / "p/b_test.go").unlink()
    found = removed_tests(str(tmp_path), base, ["p/a_test.go", "p/b_test.go"])
    assert found == [{"file": "p/a_test.go", "name": "TestB"}, {"file": "p/b_test.go", "name": "TestA"},
                     {"file": "p/b_test.go", "name": "TestB"}]


def test_renamed_untouched_and_unparsed_files(tmp_path):
    base = repo(tmp_path, {"t/test_ren.py": "def test_old():\n    pass\n", "t/test_same.py": PY_BASE,
                           "t/test_bad.py": "def test_x():\n    pass\n", "notes.md": "test_a\n"})
    write(tmp_path, {"t/test_ren.py": "def test_new():\n    pass\n", "t/test_bad.py": "def test_x(:\n",
                     "t/test_new.py": "def test_z():\n    pass\n", "notes.md": ""})
    paths = ["t/test_ren.py", "t/test_same.py", "t/test_bad.py", "t/test_new.py", "notes.md", "t/test_missing.py"]
    assert removed_tests(str(tmp_path), base, paths) == [{"file": "t/test_ren.py", "name": "test_old"}]


def test_conformance_input_lists_changed_and_removed_tests(tmp_path):
    base = repo(tmp_path, {"t/test_one.py": PY_BASE, "t/test_gone.py": "def test_g():\n    pass\n",
                           "t/test_same.py": PY_BASE})
    edited = PY_BASE.replace("def test_a():\n    pass", "def test_a():\n    assert True").replace("helper():\n    pass",
                                                                                                  "helper():\n    return 1")
    write(tmp_path, {"t/test_one.py": edited})
    (tmp_path / "t/test_gone.py").unlink()
    ctx = SimpleNamespace(top=str(tmp_path), gate=SimpleNamespace(measurer=measure),
                          git=SimpleNamespace(changed_since=lambda b: ["t/test_one.py", "t/test_gone.py", "t/test_same.py"]))
    assert changed_tests_lines(ctx, base) == ["- Tests the phase changed or removed:",
                                              "  - t/test_one.py::test_a (changed)",
                                              "  - t/test_gone.py::test_g (removed)"]
    ctx.git.changed_since = lambda b: ["t/test_same.py"]
    assert changed_tests_lines(ctx, base) == ["- Tests the phase changed or removed:", "  none"]
