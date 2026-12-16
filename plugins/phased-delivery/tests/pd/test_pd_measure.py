"""The measurer: pd.measure.measure_stage, as the gate calls it, on a change to a small committed repository, its cases
in a table; and one run of the gate's checks command in this process."""

import json
import os
import shutil
import subprocess

import pytest

from pd import measure
from pd.data.settings import load_settings

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
GO = pytest.mark.skipif(shutil.which("go") is None, reason="go not found")
HELPERS = ".phased-delivery/helpers.json"
LOG = {"name": "log", "rules": "log through log()", "forbid": [r"print\("], "interface": {"where": "src/log.py:1",
                                                                                        "shows": "s"}}
CLEAR = ": list its contract in the stage's uses or in plan.json existing"


def function(name, statements):
    return f"def {name}():\n" + "".join(f"    print({i})\n" for i in range(statements))


def chain(name, local, n, start=0):
    steps = "".join(f"    {local}{i} = rows.step{i}({local}{i - 1}, {start + i})\n" for i in range(1, n - 1))
    return f"def {name}(rows):\n    {local}0 = rows.first({start})\n{steps}    return {local}{n - 2}\n"


def branchy(name, n):
    return f"def {name}(x):\n" + "".join(f"    if x == {i}:\n        x = x.step{i}()\n" for i in range(n))


MIX = "def mix(a, b, c, d, e, f, g, h):\n    return a + b + c + d + e + f + g + h\n"
ALLOW = {"where": "src/m.py:mix", "metric": "params", "value": 8, "why": "w", "cites": {"where": "src/m.py:1", "shows": "s"}}
LOGGED = {HELPERS: json.dumps({"helpers": [LOG]}), "src/log.py": "def log(x):\n    return x\n",
          "src/app.py": "from log import log\n\n\ndef main():\n    return log(1)\n", "tools/run.sh": "set -e\n"}
ROWS = "".join(f'  {{"model": "m{i}", "effort": "high", "level": {i}}},\n' for i in range(12))
STORE = {"lib/store.py": "def _secret():\n    return 1\n\n\ndef load():\n    return _secret()\n",
         "lib/contract.py": "def api():\n    return 1\n", "lib/helper.py": "def fmt(x):\n    return str(x)\n"}
APP = ("import json\nimport store\nfrom contract import api\nfrom helper import fmt\nfrom store import _secret\n\n\n"
       "def _local():\n    return store._cache\n\n\ndef main():\n    return json.dumps([api(), fmt(1), _secret(), _local()])\n")
GO_LONG = ("package report\n\nfunc BuildReport(err error) error {\n" + "".join(f"\tfmt.Println({i})\n" for i in range(39))
           + "\tif err != nil {\n\t\treturn err\n\t}\n\treturn nil\n}\n")
GO_TEST = "package x\n\nfunc TestLong(t *testing.T) {\n" + "".join(f"\tt.Log({i})\n" for i in range(40)) + "}\n"
RETURNS = {"src/r.py": "def five(a):\n    return a, a, a, a, a\n\n\ndef four(a):\n    return a, a, a, a\n"}
GO_RETURNS = ("package r\n\nfunc Five() (int, int, int, int, int, error) {\n\treturn 1, 2, 3, 4, 5, nil\n}\n\n"
              "func three() (int, int, int, error) {\n\treturn 1, 2, 3, nil\n}\n\n"
              "func Use() int {\n\ta, _, _, _ := three()\n\treturn a\n}\n")
SCRIPT = "".join(f"print({i})\n" for i in range(26))
STATEMENTS = ("limit", "growth")
DUP = ("duplicate",)
ALL = ("limit", "growth", "orphan", "unreferenced", "residue", "forbidden", "duplicate", "boundary",
       "dense")


def f(kind, where, name, metric, value, level, detail=""):
    """A finding as the table compares it."""
    return (kind, where, name, metric, value, level, detail)


# (id, base {path: text}, change {path: text}, brief and call extras, the gate fails (a high finding), the finding
# kinds compared, those findings)
CASES = [
    ("long function", {}, {"src/report.py": function("build_report", 40)}, {}, True, STATEMENTS,
     [f("limit", "src/report.py:1", "build_report", "statements", 40, "high")]),
    ("go long function", {}, {"src/report.go": GO_LONG}, {"marks": GO}, True, STATEMENTS,
     [f("limit", "src/report.go:3", "BuildReport", "statements", 40, "high")]),
    ("over-limit function shrinks", {"src/t.py": function("tally", 30)}, {"src/t.py": function("tally", 27)}, {},
     False, ALL, []),
    # the spec's defaults: statements 25, branches 10, file lines 500; levels by how far over
    ("params allowed in the brief", {}, {"src/m.py": MIX}, {"allow": [ALLOW]}, False, STATEMENTS, []),
    # only the brief allows: a comment naming the limit changes nothing
    ("forbidden inside its own helper", LOGGED, {"src/log.py": "def log(x):\n    print(x)\n    return x\n"}, {},
     False, ("forbidden",), []),
    ("tests are not measured", {}, {"tests/test_x.py": function("test_long", 40), "x_test.go": GO_TEST}, {}, False,
     ALL, []),
    ("duplicate between new files", {}, {"src/x.py": chain("one", "a", 12), "src/y.py": chain("two", "b", 12, 50)}, {},
     False, DUP, [f("duplicate", "src/y.py:2", "", "duplicate_lines", 12, "medium", "same as src/x.py:2")]),
    ("returns limit", {}, RETURNS, {}, False, STATEMENTS,
     [f("limit", "src/r.py:1", "five", "returns", 5, "low")]),
    ("go returns", {}, {"src/r.go": GO_RETURNS}, {"marks": GO}, False, ("limit", "growth", "split"),
     [f("limit", "src/r.go:3", "Five", "returns", 5, "low"),
      f("split", "src/r.go:7", "three", "private_returns", 1, "medium")]),
]


def write(root, texts):
    for path, text in texts.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)


def committed(root, base):
    """A repository under root of one commit holding base, with an empty plan in docs/plan unless base has one."""
    write(root, {"docs/plan/plan.json": "{}", **base})
    env = {**os.environ, **GIT_ENV}
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "base"]):
        subprocess.run(["git", "-C", str(root), *args], env=env, capture_output=True, check=True)


def measured(root, base, change, extra):
    committed(root, base)
    write(root, change)
    brief = {"kind": extra.get("kind", "internals"), "files": [{"path": p} for p in change], "uses": [],
             "provides": extra.get("provides", []), "allow": extra.get("allow", [])}
    return measure.measure_stage(str(root), "HEAD", str(root / "docs/plan"), [], brief, extra.get("existing", []))


@pytest.mark.parametrize("base, change, extra, high, kinds, expected",
                         [pytest.param(*c[1:], id=c[0], marks=c[3].get("marks", ())) for c in CASES])
def test_measure_cases(tmp_path, base, change, extra, high, kinds, expected):
    result = measured(tmp_path, base, change, extra)
    found = sorted(f(x["kind"], f"{x['file']}:{x['line']}", x["name"], x["metric"], x["value"], x["level"],
                     x.get("detail", "")) for x in result["findings"] if x["kind"] in kinds)
    assert found == sorted(expected)
    assert measure.is_high(result) == high


def test_declared_helpers_and_contracts_may_be_imported(tmp_path):
    committed(tmp_path, STORE)
    write(tmp_path, {"src/app.py": APP})
    settings = {"helpers": [{"name": "fmt", "rules": "r", "forbid": [], "interface": {"where": "lib/helper.py:1"}}],
                "limits": {}}
    found = measure.measure(str(tmp_path), "HEAD", ["src/app.py"], settings,
                            {"allow": [], "contract_paths": ["lib/contract.py"]})
    assert [x["detail"] for x in found["findings"] if x["metric"] == "outside_import"] == ["store" + CLEAR]


def test_fail_level_setting_checked(tmp_path):
    write(tmp_path, {HELPERS: json.dumps({"fail_level": "low"})})
    with pytest.raises(ValueError, match="helpers.json: fail_level"):
        load_settings(str(tmp_path), None)


def test_counting_rules():
    # the parser counts by the spec's rules: a table of shapes a run-through cannot reach cheaply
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
    keys = ("statements", "nesting", "branches", "params", "dense")
    assert {k: counts["K.branchy"][k] for k in keys} == {
        "statements": 12, "nesting": 1, "branches": 4, "params": 4, "dense": []}
    assert {k: counts["dense"][k] for k in keys} == {
        "statements": 8, "nesting": 3, "branches": 5, "params": 2,
        "dense": [("nested_conditional", 19), ("comprehension_fors", 20)]}
    assert [measure.level_of(n / 25) for n in (31, 32, 38)] == ["low", "medium", "high"]


@pytest.mark.parametrize("imported, user, lines", [
    pytest.param("from .m import f as f", "import x\n\nx.measurer.f()\n", [], id="re-export used elsewhere"),
])
def test_only_an_explicit_reexport_counts_other_files_references(tmp_path, imported, user, lines):
    committed(tmp_path, {"pkg/__init__.py": "X = 1\n", "pkg/m.py": "def f():\n    return 1\n"})
    write(tmp_path, {"pkg/__init__.py": f"X = 1\n{imported}\n", "user.py": user})
    result = measure.measure(str(tmp_path), "HEAD", ["pkg/__init__.py"], load_settings(str(tmp_path), None),
                             {"allow": [], "contract_paths": []})
    assert [x["line"] for x in result["findings"] if x["kind"] == "unreferenced"] == lines
