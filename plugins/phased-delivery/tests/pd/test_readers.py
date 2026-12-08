"""plan_readers: tracked test files importing a phase's non-test files, listed as reader items with stable ids.
stage_readers: tracked files outside a stage's files reading a name it changes or retires, one hit per file."""

from pd.services.readers import plan_readers, stage_readers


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


def brief(files, provides=(), retires=(), uses=()):
    return {"files": [{"path": p, "action": a, "role": "", "lines": "under 30"} for p, a in files],
            "provides": [{"kind": k, "name": n, "shape": "", "used_by": []} for k, n in provides], "uses": list(uses),
            "load": {"retires": list(retires)}}


def test_stage_readers_retired_text(tmp_path):
    tracked = write(tmp_path, {
        "tests/test_old.py": "assert cfg['old_limit']\nassert 'old_limit'\n",
        "tests/test_in_stage.py": "old_limit = 1\n", "tests/test_legacy.py": "# covers legacy.py\n",
        "tests/test_none.py": "pass\n", "app/uses.py": "old_limit = 2\n",
        "tests/test_a.py": "assert 'fact-unanswered' in out\n", "tests/test_prose.py": "the error\n"})
    b = brief([("tests/test_in_stage.py", "edit"), ("app/legacy.py", "delete")],
              retires=["the `fact-unanswered` error", "old_limit"])
    assert stage_readers(str(tmp_path), tracked, b) == [
        {"file": "tests/test_a.py", "evidence": "names fact-unanswered", "rule": "tests"},
        {"file": "tests/test_legacy.py", "evidence": "names legacy.py", "rule": "tests"},
        {"file": "tests/test_old.py", "evidence": "names old_limit", "rule": "tests"}]


def test_stage_readers_keys_and_docs(tmp_path):
    tracked = write(tmp_path, {
        "config.json": '{"why": {\n  "reason": "x"\n}}\n', "notes.txt": "the reason is plain\n",
        "docs/guide.md": "Call stage_readers to list readers.\n", "docs/other.md": "stage_readers_x only\n"})
    b = brief([("pd/readers.py", "edit")], provides=[("format", "reason"), ("function", "stage_readers")])
    assert stage_readers(str(tmp_path), tracked, b) == [
        {"file": "config.json", "evidence": 'key "reason" under "why"', "rule": "keys"},
        {"file": "docs/guide.md", "evidence": "names stage_readers", "rule": "docs"}]
    used = write(tmp_path / "used", {"config.json": '{"item": 1}\n', "docs/guide.md": "Each item is listed.\n"})
    only_used = brief([("pd/readers.py", "edit")], provides=[("format", "reason")], uses=["item"])
    assert stage_readers(str(tmp_path / "used"), used, only_used) == []


def test_stage_readers_callers(tmp_path):
    tracked = write(tmp_path, {
        "app/__init__.py": "", "app/views.py": "def render():\n    pass\n",
        "app/main.py": "import app.views\napp.views.render()\n", "app/other.py": "def render():\n    pass\n",
        "web/page.js": "render();\n", "web/rendering.js": "rendered();\n"})
    b = brief([("app/views.py", "edit")], provides=[("function", "render")])
    assert stage_readers(str(tmp_path), tracked, b) == [
        {"file": "app/main.py", "evidence": "calls render", "rule": "callers"},
        {"file": "web/page.js", "evidence": "calls render", "rule": "callers"}]
