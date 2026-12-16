"""plan_readers: tracked test files importing a phase's non-test files, listed as reader items with stable ids."""

from pd.services.readers import plan_readers


def write(root, texts):
    for path, text in texts.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return sorted(texts)


def phase(num, *paths):
    return {"phase": num, "files": [{"path": p, "action": "edit", "lines": "under 30"} for p in paths]}


def test_plan_readers_resolves_nested_packages(tmp_path):
    tracked = write(tmp_path, {
        "plug/pd/__init__.py": "", "plug/pd/services/__init__.py": "", "plug/pd/services/run.py": "",
        "plug/tests/pd/test_run.py": "import pd.services.run\n", "plug/tests/pd/test_from.py": "from pd.services import run\n"})
    plan = {"phases": [phase("01", "plug/pd/services/run.py")]}
    assert [(r["id"], r["file"]) for r in plan_readers(str(tmp_path), tracked, plan)] == [
        ("r1", "plug/tests/pd/test_from.py"), ("r2", "plug/tests/pd/test_run.py")]
