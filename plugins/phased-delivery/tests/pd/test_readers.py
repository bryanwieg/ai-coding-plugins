"""plan_readers: tracked test files importing a phase's non-test files, listed as reader items with stable ids."""

from pd.services.readers import plan_readers


def write(root, texts):
    for path, text in texts.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return sorted(texts)


def phase(num, *paths):
    return {"phase": num, "files": [{"path": p, "action": "edit", "lines": "under 30"} for p in paths]}


def test_plan_readers_matches_imports(tmp_path):
    tracked = write(tmp_path, {
        "app/__init__.py": "", "app/views.py": "def show():\n    pass\n",
        "app/main.py": "import app.views\n", "tests/test_views.py": "from app.views import show\n",
        "tests/test_other.py": "import os\n", "tests/helpers.py": "def helper():\n    pass\n",
        "tests/test_helpers.py": "import tests.helpers\n"})
    plan = {"phases": [phase("01", "app/views.py"), phase("02", "tests/helpers.py")]}
    assert plan_readers(str(tmp_path), tracked, plan) == [
        {"id": "r1", "kind": "reader", "evidence": "tests/test_views.py imports app/views.py", "rule": "imports",
         "file": "tests/test_views.py", "phase": "01"}]


def test_plan_readers_keeps_stored_ids(tmp_path):
    tracked = write(tmp_path, {
        "a.py": "", "b.py": "", "tests/test_a.py": "import a\n", "tests/test_b.py": "import b\n"})
    stored = {"id": "r1", "kind": "reader", "evidence": "stored", "rule": "imports", "file": "tests/test_b.py",
              "phase": "02"}
    plan = {"phases": [phase("01", "a.py"), phase("02", "b.py")], "readers": [stored]}
    first = plan_readers(str(tmp_path), tracked, plan)
    assert first == [stored, {"id": "r2", "kind": "reader", "evidence": "tests/test_a.py imports a.py",
                              "rule": "imports", "file": "tests/test_a.py", "phase": "01"}]
    assert plan_readers(str(tmp_path), tracked, {**plan, "readers": first}) == first


def test_plan_readers_resolves_nested_packages(tmp_path):
    tracked = write(tmp_path, {
        "plug/pd/__init__.py": "", "plug/pd/services/__init__.py": "", "plug/pd/services/run.py": "",
        "plug/tests/pd/test_run.py": "import pd.services.run\n", "plug/tests/pd/test_from.py": "from pd.services import run\n"})
    plan = {"phases": [phase("01", "plug/pd/services/run.py")]}
    assert [(r["id"], r["file"]) for r in plan_readers(str(tmp_path), tracked, plan)] == [
        ("r1", "plug/tests/pd/test_from.py"), ("r2", "plug/tests/pd/test_run.py")]

