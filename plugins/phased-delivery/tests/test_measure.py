import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


_spec = importlib.util.spec_from_file_location("measure", Path(__file__).resolve().parents[1] / "scripts" / "measure.py")
measure = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(measure)


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build-check.py"
PHASE = "docs/plan/01-demo"
TAG = "[measure-01.1] "
HELPERS = ".phased-delivery/helpers.json"
LOG = {"name": "log", "rules": "log through log()", "forbid": [r"print\("], "interface": {"where": "src/log.py:1",
                                                                                        "shows": "s"}}
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
PLAN = {"format": 2, "description": "Demo", "goal": "g", "why": "w", "size": {"verdict": "full", "evidence": ["e"]},
        "outcomes": [], "decisions": [], "existing": [],
        "phases": [{"phase": "01", "dir": "01-demo", "name": "Demo", "kind": "code", "depends_on": []}]}
PHASE_JSON = {"brief": {"role": "r", "why": "w", "how": "h", "before": "b", "after": "a", "assumptions": [],
                        "test_budget": "1 s", "notes": []}, "record": {}}


def brief(files, allow, provides=()):
    return {"revision": 1, "title": "t", "kind": "internals", "order": "first",
            "files": [{"path": p, "action": "edit", "role": "r", "lines": "under 30"} for p in files],
            "provides": list(provides), "uses": [], "goal": "g", "context": {"builds_on": [], "code_read": [], "design": []},
            "behaviour": [], "external_inputs": [], "tests": [], "done_when": ["d"], "checks": [],
            "out_of_scope": [], "model_basis": dict.fromkeys("JRCKPVS", 0), **({"allow": allow} if allow else {})}


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV}, capture_output=True, check=True)


def gate(repo, base, change, allow=(), provides=()):
    """Commit BASE {path: text} with a one-stage plan over CHANGE's paths, apply CHANGE (None deletes), run checks.

    (exit code, findings, paths not measured).
    """
    for path, text in {**base, f"{PHASE}/phase.json": json.dumps(PHASE_JSON),
                       "docs/plan/plan.json": json.dumps(PLAN),
                       f"{PHASE}/01.1.json": json.dumps({"brief": brief(change, list(allow), provides), "record": {}})}.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    env = {k: v for k, v in {**os.environ, **GIT_ENV}.items() if k != "CLAUDE_BUILD_COMMANDS"}
    assert subprocess.run(["python3", str(SCRIPT), "start", PHASE], cwd=repo, env=env).returncode == 0
    for path, text in change.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).unlink() if text is None else (repo / path).write_text(text)
    run = subprocess.run(["python3", str(SCRIPT), "checks", PHASE, "01.1"], cwd=repo, env=env,
                         capture_output=True, text=True)
    lines = [x[len(TAG):] for x in run.stderr.splitlines() if x.startswith(TAG)]
    return (run.returncode, [json.loads(x) for x in lines if x.startswith("{")],
            [x[len("not measured: "):] for x in lines if x.startswith("not measured: ")])


def function(name, statements, params="", indent="    "):
    return f"def {name}({params}):\n" + "".join(f"{indent}print({i})\n" for i in range(statements))


def repos(tmp_path, n):
    return [tmp_path / f"r{i}" for i in range(n)]


def test_long_function_fails_gate(tmp_path):
    code, findings, _ = gate(tmp_path, {}, {"src/report.py": function("build_report", 40)})
    assert code == 1
    assert {"kind": "limit", "file": "src/report.py", "name": "build_report", "metric": "statements",
            "value": 40, "limit": 25, "level": "high"}.items() <= next(
        f for f in findings if f["metric"] == "statements").items()


@pytest.mark.skipif(shutil.which("go") is None, reason="go not found")
def test_go_function_over_limit(tmp_path):
    body = "".join(f"\tfmt.Println({i})\n" for i in range(39))
    check = "\tif err != nil {\n\t\treturn err\n\t}\n"
    code, findings, _ = gate(tmp_path, {}, {"src/report.go": f"package report\n\nfunc BuildReport(err error) error {{\n"
                                                             f"{body}{check}\treturn nil\n}}\n"})
    assert code == 1
    assert {"kind": "limit", "file": "src/report.go", "name": "BuildReport", "metric": "statements",
            "value": 40, "limit": 25, "level": "high"}.items() <= next(
        f for f in findings if f["metric"] == "statements").items()


@pytest.mark.skipif(shutil.which("go") is None, reason="go not found")
def test_go_residue(tmp_path):
    code = ("package r\n\nfunc get(url string) string {\n\treturn url\n}\n\n"
            "func afterReturn() int {\n\treturn 1\n\tprintln(2)\n}\n\n"
            "func commented() int {\n\t// total := count(rows)\n\t// return total\n\treturn 0\n}\n\n"
            "func fetch(url string) string {\n\treturn get(url)\n}\n\nvar Fetch = fetch\n\n"
            "func unusedParam(a int, b int) int {\n\treturn a\n}\n")
    code_exit, findings, _ = gate(tmp_path, {}, {"src/r.go": code})
    assert code_exit == 1
    assert {(f["name"], f["metric"], f["level"]) for f in findings if f["kind"] == "residue"} == {
        ("afterReturn", "unreachable", "high"), ("commented", "commented_code", "medium"),
        ("fetch", "forwarding", "medium"), ("Fetch", "alias", "medium"), ("unusedParam", "unused_param", "medium")}


def test_orphan_fails_gate(tmp_path):
    base = {"src/helpers.py": "def fmt(x):\n    return str(x)\n",
            "src/app.py": "from helpers import fmt\n\n\ndef main():\n    return fmt(1)\n",
            "tests/test_helpers.py": "from helpers import fmt\n\n\ndef test_fmt():\n    assert fmt(1) == '1'\n"}
    code, findings, _ = gate(tmp_path, base, {"src/app.py": "def main():\n    return str(1)\n"})
    assert code == 1
    assert any(f["kind"] == "orphan" and f["name"] == "fmt" and f["file"] == "src/helpers.py" for f in findings)


def test_growth_of_over_limit_function(tmp_path):
    grown, changed, shrunk = repos(tmp_path, 3)
    base = function("tally", 30)
    code, findings, _ = gate(grown, {"src/t.py": base}, {"src/t.py": function("tally", 32)})
    assert code == 1
    assert any(f["kind"] == "growth" and f["name"] == "tally" and f["level"] in ("medium", "high")
               and f["detail"] == "was 30" for f in findings)
    assert gate(changed, {"src/t.py": base}, {"src/t.py": base.replace("print(3)", "print(-3)")})[0] == 0
    assert gate(shrunk, {"src/t.py": base}, {"src/t.py": function("tally", 27)})[0] == 0


def test_spec_defaults(tmp_path):
    def branchy(name, n):
        return f"def {name}(x):\n" + "".join(f"    if x == {i}:\n        x = x.step{i}()\n" for i in range(n))

    def padded(text, lines):
        return text + "".join(f"P{i} = {i}\n" for i in range(lines - text.count("\n")))

    base = padded(function("tally", 30) + "\n\n", 620)
    grown = padded(function("tally", 32) + "\n\n" + branchy("eleven", 11) + "\n\n" + branchy("nine", 9) + "\n\n", 640)
    _, findings, _ = gate(tmp_path, {"src/t.py": base}, {"src/t.py": grown})
    sizes = {(f["kind"], f["name"], f["metric"]): (f["value"], f["limit"], f["level"]) for f in findings
             if f["kind"] in ("limit", "growth")}
    assert sizes == {("limit", "eleven", "branches"): (11, 10, "low"),
                     ("growth", "", "file_lines"): (640, 500, "medium"),
                     ("growth", "tally", "statements"): (32, 25, "high")}, findings


def test_allow_removes_finding(tmp_path):
    plain, allowed, commented = repos(tmp_path, 3)
    code = "def mix(a, b, c, d, e, f, g, h):\n    return a + b + c + d + e + f + g + h\n"
    allow = {"where": "src/m.py:mix", "metric": "params", "value": 8, "why": "w",
             "cites": {"where": "src/m.py:1", "shows": "s"}}
    without = gate(plain, {}, {"src/m.py": code})[1]
    assert any(f["metric"] == "params" and f["name"] == "mix" for f in without)
    assert not [f for f in gate(allowed, {}, {"src/m.py": code}, [allow])[1] if f["metric"] == "params"]
    noted = code.replace("):\n", "):  # measure: allow params 8\n", 1)
    assert gate(commented, {}, {"src/m.py": noted})[1] == without


def test_forbidden_helper_pattern_fails_gate(tmp_path):
    py, sh, own, quoted = repos(tmp_path, 4)
    base = {HELPERS: json.dumps({"helpers": [LOG]}), "src/log.py": "def log(x):\n    return x\n",
            "src/app.py": "from log import log\n\n\ndef main():\n    return log(1)\n", "tools/run.sh": "set -e\n"}
    added = base["src/app.py"] + "\n\ndef shout():\n    print(2)\n"

    def forbidden(repo, change):
        code, findings, _ = gate(repo, base, change)
        return code, [(f["file"], f["line"], f["name"], f["level"]) for f in findings if f["kind"] == "forbidden"]
    assert forbidden(py, {"src/app.py": added}) == (1, [("src/app.py", 9, "log", "high")])
    assert forbidden(sh, {"tools/run.sh": "set -e\nprint(1)\n"}) == (1, [("tools/run.sh", 2, "log", "high")])
    assert forbidden(own, {"src/log.py": "def log(x):\n    print(x)\n    return x\n"})[1] == []
    quoting = base["src/app.py"] + "\n\ndef shout():\n    # print(2)\n    return 'print(2)'\n"
    assert forbidden(quoted, {"src/app.py": quoting})[1] == []


def test_tests_and_other_languages(tmp_path):
    py_test, go_test, php = repos(tmp_path, 3)
    assert gate(py_test, {}, {"tests/test_x.py": function("test_long", 40)}) == (0, [], [])
    go = "package x\n\nfunc TestLong(t *testing.T) {\n" + "".join(f"\tt.Log({i})\n" for i in range(40)) + "}\n"
    assert gate(go_test, {}, {"x_test.go": go}) == (0, [], [])
    block = "".join(f"echo $row{i} . ' ' . $col{i};\n" for i in range(8))
    _, findings, not_measured = gate(php, {HELPERS: json.dumps({"helpers": [LOG]})},
                                     {"web/page.php": f"<?php\n{block}\nprint($row);\n{block}"})
    assert not_measured == ["web/page.php"]
    assert any(f["kind"] == "duplicate" and f["file"] == "web/page.php" for f in findings)
    assert [(f["kind"], f["file"], f["line"], f["name"]) for f in findings if f["level"] == "high"] == [
        ("forbidden", "web/page.php", 11, "log")]


def test_residue_findings(tmp_path):
    code = ("def get(url):\n    return url\n\n\n"
            "def unused_local():\n    spare = 1\n    return 2\n\n\n"
            "def after_return():\n    return 1\n    print(2)\n\n\n"
            "def commented():\n    # total = count(rows)\n    # return total\n    return 0\n\n\n"
            "def fetch(url):\n    return get(url)\n\n\n"
            "def load_old():\n    return 3\n")
    _, findings, _ = gate(tmp_path, {}, {"src/r.py": code})
    residue = {f["name"] for f in findings if f["kind"] == "residue"}
    assert {"unused_local", "after_return", "commented", "fetch", "load_old"} <= residue


CLEAR = ": list its contract in the stage's uses or in plan.json existing"


def test_boundary_findings(tmp_path):
    base = {"lib/store.py": "def _secret():\n    return 1\n\n\ndef load():\n    return _secret()\n",
            "lib/contract.py": "def api():\n    return 1\n", "lib/helper.py": "def fmt(x):\n    return str(x)\n"}
    app = ("import json\nimport store\nfrom contract import api\nfrom helper import fmt\nfrom store import _secret\n\n\n"
           "def _local():\n    return store._cache\n\n\n"
           "def main():\n    return json.dumps([api(), fmt(1), _secret(), _local()])\n")
    code, findings, _ = gate(tmp_path, base, {"src/app.py": app})
    assert code == 1
    assert sorted((f["metric"], f["detail"], f["level"]) for f in findings if f["kind"] == "boundary") == [
        ("outside_import", "contract" + CLEAR, "medium"), ("outside_import", "helper" + CLEAR, "medium"),
        ("outside_import", "store" + CLEAR, "medium"), ("private_attribute", "store._cache", "high"),
        ("private_import", "store._secret", "high")]
    declared = measure.measure(str(tmp_path), "HEAD", ["src/app.py"],
                               {"helpers": [{"name": "fmt", "rules": "r", "forbid": [], "interface": {"where": "lib/helper.py:1"}}],
                                "limits": {}},
                               {"allow": [], "contract_paths": ["lib/contract.py"]})
    assert [f["detail"] for f in declared["findings"] if f["metric"] == "outside_import"] == ["store" + CLEAR]


def test_plan_contracts_are_importable(tmp_path):
    # a contract an earlier stage of the plan provides counts as existing: its non-test files may be imported
    store = {"kind": "function", "name": "store.load", "shape": "load() -> int", "used_by": ["01.2"]}
    stages = {"01.1": {**brief(["lib/store.py", "tests/test_store.py"], (), [store])},
              "01.2": {**brief(["src/app.py"], ()), "uses": ["store.load"]}}
    (tmp_path / "01-demo").mkdir()
    (tmp_path / "plan.json").write_text(json.dumps(PLAN))
    for sid, b in stages.items():
        (tmp_path / "01-demo" / f"{sid}.json").write_text(json.dumps({"brief": b, "record": {}}))
    (tmp_path / "01-demo" / "phase.json").write_text(json.dumps(PHASE_JSON))
    existing = measure.plan_existing(str(tmp_path))
    assert measure.stage_scope(stages["01.2"], existing)["contract_paths"] == ["lib/store.py"]


def test_counting_rules():
    source = ("class K:\n"
              "    def branchy(self, a, *rest, b=1, **more):\n"
              "        \"\"\"Doc.\"\"\"\n"
              "        with open(a) as f:\n"
              "            if a:\n                x = 1\n"
              "            elif b:\n                x = 2\n"
              "            elif f:\n                x = 3\n"
              "            elif rest:\n                x = 4\n"
              "        def inner():\n            return x\n"
              "        return inner\n\n\n"
              "def dense(a, b):\n"
              "    pick = 1 if a else 2 if b else 3\n"
              "    pairs = [(x, y) for x in a for y in b]\n"
              "    for x in a:\n        while x:\n            try:\n                x -= 1\n"
              "            except ValueError:\n                pass\n"
              "    return pick, pairs\n")
    counts = measure.python_counts(source)["functions"]
    branchy, dense = counts["K.branchy"], counts["dense"]
    assert {k: branchy[k] for k in ("statements", "nesting", "branches", "params", "dense")} == {
        "statements": 12, "nesting": 1, "branches": 4, "params": 4, "dense": []}
    assert {k: dense[k] for k in ("statements", "nesting", "branches", "params", "dense")} == {
        "statements": 8, "nesting": 3, "branches": 5, "params": 2,
        "dense": [("nested_conditional", 19), ("comprehension_fors", 20)]}
    assert [measure.level_of(n / 25) for n in (31, 32, 38)] == ["low", "medium", "high"]


def test_dense_levels(tmp_path):
    source = ("def dense(phases, a, b, c):\n"
              "    flat = [s for ph in phases for s in ph.stages]\n"
              "    kept = [s for ph in phases for s in ph.stages if s]\n"
              "    picked = [s if a else b for ph in phases for s in ph.stages]\n"
              "    three = [s for ph in phases for st in ph.stages for s in st]\n"
              "    pick = 1 if a else 2 if b else 3\n"
              "    return flat, kept, picked, three, pick\n")
    findings = gate(tmp_path, {}, {"src/d.py": source})[1]
    assert sorted((f["line"], f["metric"], f["level"]) for f in findings if f["kind"] == "dense") == [
        (2, "flatten_fors", "low"), (3, "comprehension_fors", "medium"), (4, "comprehension_fors", "medium"),
        (5, "comprehension_fors", "medium"), (6, "nested_conditional", "medium")]


def chain(name, local, n, start=0):
    steps = "".join(f"    {local}{i} = rows.step{i}({local}{i - 1}, {start + i})\n" for i in range(1, n - 1))
    return f"def {name}(rows):\n    {local}0 = rows.first({start})\n{steps}    return {local}{n - 2}\n"


def test_duplicate_and_candidates(tmp_path):
    twelve, thirty, untracked, called, short, brackets, php, candidate, data, common = repos(tmp_path, 10)

    def duplicates(repo, base, change):
        code, findings, _ = gate(repo, base, change)
        return code, [(f["file"], f["line"], f["value"], f["level"], f["detail"])
                      for f in findings if f["kind"] == "duplicate"]

    assert duplicates(twelve, {"src/a.py": chain("tally", "t", 12)}, {"src/b.py": chain("count", "u", 12, 100)}) == (
        0, [("src/b.py", 2, 12, "medium", "same as src/a.py:2")])
    assert duplicates(thirty, {"src/a.py": chain("tally", "t", 30)}, {"src/b.py": chain("count", "u", 30, 100)}) == (
        0, [("src/b.py", 2, 30, "medium", "same as src/a.py:2")])
    assert duplicates(untracked, {}, {"src/x.py": chain("one", "a", 12), "src/y.py": chain("two", "b", 12, 50)}) == (
        0, [("src/y.py", 2, 12, "medium", "same as src/x.py:2")])
    options = ["repo", "base", "stage", "out", "mode", "level", "limit", "depth"]
    block = "def options(p):\n" + "".join(f"    p.add_{o}(required=True)\n" for o in options)
    other = block.replace("add_", "set_")
    assert duplicates(called, {"src/a.py": block}, {"src/b.py": other}) == (0, [])
    assert duplicates(short, {"src/a.py": chain("tally", "t", 5)}, {"src/b.py": chain("count", "u", 5, 100)}) == (0, [])
    marks = "import os\nimport re\nfrom ast import parse\n(\n)\n\n[\n],\n{\n};\n" * 3
    assert duplicates(brackets, {"web/a.txt": marks}, {"web/b.txt": marks}) == (0, [])
    page = "".join(f"echo $row{i} . ' ' . $col{i};\n" for i in range(8))
    assert duplicates(php, {"web/a.php": f"<?php\n{page}"}, {"web/b.php": "<?php\n" + page.replace(" . ", ".  ")}) == (
        0, [("web/b.php", 1, 9, "low", "same as web/a.php:1")])
    # generated data repeats its keys: a JSON table copied twice is no duplicate finding
    rows = "".join(f'  {{"model": "m{i}", "effort": "high", "level": {i}}},\n' for i in range(12))
    assert duplicates(data, {"data/a.json": f"[\n{rows}]\n"}, {"data/b.json": f"[\n{rows}]\n"}) == (0, [])
    _, findings, _ = gate(candidate, {"src/conf.py": "def read_config(path):\n    return open(path).read()\n"},
                          {"src/load.py": "def load_config(path):\n    return path.strip()\n"})
    assert [(f["name"], f["level"], f["detail"]) for f in findings if f["kind"] == "candidate"] == [
        ("load_config", "low", "src/conf.py:read_config")]
    # a last word three files share is a convention: a new `main` or `*_of` beside them names no candidate
    base = {f"src/s{i}.py": f"def main(argv):\n    return {i}\n\n\ndef key_of(row):\n    return row[{i}]\n" for i in range(3)}
    _, findings, _ = gate(common, base, {"src/new.py": "def main(argv):\n    return 9\n\n\ndef name_of(row):\n    return row.name\n"})
    assert [f for f in findings if f["kind"] == "candidate"] == []


def test_reference_files_not_compared(tmp_path):
    # build.json's reference globs: old code kept beside its rewrite is no duplicate or candidate source
    plain, referenced = repos(tmp_path, 2)
    old = {"src/old.py": chain("tally", "t", 12) + "\n\ndef read_config(path):\n    return open(path).read()\n"}
    change = {"src/b.py": chain("count", "u", 12, 100) + "\n\ndef load_config(path):\n    return path.strip()\n"}
    kinds = lambda findings: sorted({f["kind"] for f in findings if f["kind"] in ("duplicate", "candidate")})
    assert kinds(gate(plain, old, change)[1]) == ["candidate", "duplicate"]
    build = {"docs/plan/build.json": json.dumps({"reference": ["src/old.py"]})}
    assert kinds(gate(referenced, {**old, **build}, change)[1]) == []


def test_fail_level_medium(tmp_path):
    # build.json's fail_level medium makes a medium finding high, so the gate fails on it
    plain, strict, bad = repos(tmp_path, 3)
    change = {"src/d.py": "def pick(a, b):\n    return 1 if a else 2 if b else 3\n"}
    levels = lambda result: [(f["metric"], f["level"]) for f in result[1] if f["kind"] == "dense"]
    as_today = gate(plain, {}, change)
    assert (as_today[0], levels(as_today)) == (0, [("nested_conditional", "medium")])
    medium = gate(strict, {"docs/plan/build.json": json.dumps({"fail_level": "medium"})}, change)
    assert (medium[0], levels(medium)) == (1, [("nested_conditional", "high")])
    (bad / HELPERS).parent.mkdir(parents=True)
    (bad / HELPERS).write_text(json.dumps({"fail_level": "low"}))
    with pytest.raises(ValueError, match="helpers.json: fail_level"):
        measure.practice_settings.load_settings(str(bad), None)


def test_provided_function_not_unreferenced(tmp_path):
    # a function the stage provides is for a later stage: not unreferenced now; one it does not provide still is
    plain, provided = repos(tmp_path, 2)
    change = {"src/rates.py": "def set_rates(path, rate):\n    return path, rate\n"}
    contract = {"kind": "function", "name": "rates.set_rates", "shape": "set_rates(path: str, rate: float) -> tuple",
                "used_by": []}
    kinds = lambda findings: [f["name"] for f in findings if f["kind"] == "unreferenced"]
    assert kinds(gate(plain, {}, change)[1]) == ["set_rates"]
    assert kinds(gate(provided, {}, change, provides=[contract])[1]) == []
