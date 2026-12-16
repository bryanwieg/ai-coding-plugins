"""The measurer: pd.measure.measure_stage, as the gate calls it, on a change to a small committed repository, its cases
in a table; and one run of the gate's checks command in this process."""

import contextlib
import io
import json
import os
import shutil
import subprocess

import pytest

from pd import measure
from pd.cli import build_check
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


def padded(text, lines):
    return text + "".join(f"P{i} = {i}\n" for i in range(lines - text.count("\n")))


MIX = "def mix(a, b, c, d, e, f, g, h):\n    return a + b + c + d + e + f + g + h\n"
ALLOW = {"where": "src/m.py:mix", "metric": "params", "value": 8, "why": "w", "cites": {"where": "src/m.py:1", "shows": "s"}}
LOGGED = {HELPERS: json.dumps({"helpers": [LOG]}), "src/log.py": "def log(x):\n    return x\n",
          "src/app.py": "from log import log\n\n\ndef main():\n    return log(1)\n", "tools/run.sh": "set -e\n"}
PAGE = "".join(f"echo $row{i} . ' ' . $col{i};\n" for i in range(8))
OPTIONS = "def options(p):\n" + "".join(f"    p.add_{o}(required=True)\n" for o in ["repo", "base", "stage", "out",
                                                                                     "mode", "level", "limit", "depth"])
ROWS = "".join(f'  {{"model": "m{i}", "effort": "high", "level": {i}}},\n' for i in range(12))
MARKS = "import os\nimport re\nfrom ast import parse\n(\n)\n\n[\n],\n{\n};\n" * 3
STORE = {"lib/store.py": "def _secret():\n    return 1\n\n\ndef load():\n    return _secret()\n",
         "lib/contract.py": "def api():\n    return 1\n", "lib/helper.py": "def fmt(x):\n    return str(x)\n"}
APP = ("import json\nimport store\nfrom contract import api\nfrom helper import fmt\nfrom store import _secret\n\n\n"
       "def _local():\n    return store._cache\n\n\ndef main():\n    return json.dumps([api(), fmt(1), _secret(), _local()])\n")
TRUSTED = {"src/app.py": "import store\nfrom contract import api\n\n\ndef main():\n    return api(), store.load()\n"}
CONTRACT_API = [{"name": "contract.api", "path": "lib/contract.py"}]
RESIDUE = ("def get(url):\n    return url\n\n\ndef unused_local():\n    spare = 1\n    return 2\n\n\n"
           "def after_return():\n    return 1\n    print(2)\n\n\n"
           "def commented():\n    # total = count(rows)\n    # return total\n    return 0\n\n\n"
           "def fetch(url):\n    return get(url)\n\n\ndef load_old():\n    return 3\n")
DENSE = ("def dense(phases, a, b, c):\n"
         "    flat = [s for ph in phases for s in ph.stages]\n"
         "    kept = [s for ph in phases for s in ph.stages if s]\n"
         "    picked = [s if a else b for ph in phases for s in ph.stages]\n"
         "    three = [s for ph in phases for st in ph.stages for s in st]\n"
         "    pick = 1 if a else 2 if b else 3\n"
         "    return flat, kept, picked, three, pick\n")
GO_RESIDUE = ("package r\n\nfunc get(url string) string {\n\treturn url\n}\n\nfunc afterReturn() int {\n\treturn 1\n"
              "\tprintln(2)\n}\n\nfunc commented() int {\n\t// total := count(rows)\n\t// return total\n\treturn 0\n}\n\n"
              "func fetch(url string) string {\n\treturn get(url)\n}\n\nvar Fetch = fetch\n\n"
              "func unusedParam(a int, b int) int {\n\treturn a\n}\n")
GO_LONG = ("package report\n\nfunc BuildReport(err error) error {\n" + "".join(f"\tfmt.Println({i})\n" for i in range(39))
           + "\tif err != nil {\n\t\treturn err\n\t}\n\treturn nil\n}\n")
GO_TEST = "package x\n\nfunc TestLong(t *testing.T) {\n" + "".join(f"\tt.Log({i})\n" for i in range(40)) + "}\n"
RATES = {"src/rates.py": "def set_rates(path, rate):\n    return path, rate\n"}
DEFAULTED = {"src/rates.py": "def set_rates(path, rate=1.0):\n    return path, rate\n"}
RATE = {"kind": "function", "name": "rates.set_rates", "shape": "set_rates(path: str, rate: float) -> tuple",
        "used_by": []}
CONSTRUCTED = {"src/rates.py": "class Rates:\n    def __init__(self, path, rate=1.0):\n        self.path, self.rate = path, rate\n",
               "src/use.py": "from rates import Rates\n\n\ndef cheap(path):\n    return Rates(path, 0.5).rate\n"}
SCAFFOLD = {"src/mock.py": "def scaffold(path, size):\n    return None\n"}
OLD_CODE = {"src/old.py": chain("tally", "t", 12) + "\n\ndef read_config(path):\n    return open(path).read()\n"}
REWRITE = {"src/b.py": chain("count", "u", 12, 100) + "\n\ndef load_config(path):\n    return path.strip()\n"}
RETURNS = {"src/r.py": "def five(a):\n    return a, a, a, a, a\n\n\ndef four(a):\n    return a, a, a, a\n"}
SPREAD = ("def _triple(a):\n    return a, a, a\n\n\ndef _shared(a):\n    return a, a, a\n\n\n"
          "def main(a):\n    return _triple(a), _shared(a), _shared(a)\n")
GO_RETURNS = ("package r\n\nfunc Five() (int, int, int, int, int, error) {\n\treturn 1, 2, 3, 4, 5, nil\n}\n\n"
              "func three() (int, int, int, error) {\n\treturn 1, 2, 3, nil\n}\n\n"
              "func Use() int {\n\ta, _, _, _ := three()\n\treturn a\n}\n")
SCRIPT = "".join(f"print({i})\n" for i in range(26))
CONSTANTS = ("import os\n\n" + "".join(f"C{i} = {i}\n" for i in range(40))
             + "\n\ndef path():\n    return os.sep\n")
MODES = ("import sys\n\n\nclass Modes:\n" + "".join(f"    if sys.flags.debug == {i}:\n        LEVEL = {i}\n"
                                                    for i in range(11))
         + "\n    def run(self, x):\n        if x:\n            return 1\n        return 0 if self else 2\n")
GO_TABLE = ("package t\n\nvar level = func(x int) int {\n" + "".join(f"\tif x == {i} {{\n\t\tx++\n\t}}\n" for i in range(11))
            + "\treturn x\n}\n")
STATEMENTS = ("limit", "growth")
DUP = ("duplicate",)
CAND = ("candidate",)
ALL = ("limit", "growth", "orphan", "unreferenced", "residue", "forbidden", "duplicate", "candidate", "boundary",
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
    ("go residue", {}, {"src/r.go": GO_RESIDUE}, {"marks": GO}, True, ("residue",),
     [f("residue", "src/r.go:13", "commented", "commented_code", 1, "medium"),
      f("residue", "src/r.go:18", "fetch", "forwarding", 1, "medium"),
      f("residue", "src/r.go:22", "Fetch", "alias", 1, "medium"),
      f("residue", "src/r.go:24", "unusedParam", "unused_param", 1, "medium"),
      f("residue", "src/r.go:9", "afterReturn", "unreachable", 1, "high")]),
    ("orphan", {"src/helpers.py": "def fmt(x):\n    return str(x)\n",
                "src/app.py": "from helpers import fmt\n\n\ndef main():\n    return fmt(1)\n",
                "tests/test_helpers.py": "from helpers import fmt\n\n\ndef test_fmt():\n    assert fmt(1) == '1'\n"},
     {"src/app.py": "def main():\n    return str(1)\n"}, {}, True, ALL,
     [f("orphan", "src/helpers.py:1", "fmt", "references", 0, "high", "was 1")]),
    ("over-limit function grows", {"src/t.py": function("tally", 30)}, {"src/t.py": function("tally", 32)}, {}, True,
     ALL, [f("growth", "src/t.py:1", "tally", "statements", 32, "high", "was 30")]),
    ("over-limit function changes", {"src/t.py": function("tally", 30)},
     {"src/t.py": function("tally", 30).replace("(3)", "(-3)")}, {}, False, ALL, []),
    ("over-limit function shrinks", {"src/t.py": function("tally", 30)}, {"src/t.py": function("tally", 27)}, {},
     False, ALL, []),
    # the spec's defaults: statements 25, branches 10, file lines 500; levels by how far over
    ("spec defaults", {"src/t.py": padded(function("tally", 30) + "\n\n", 620)},
     {"src/t.py": padded(function("tally", 32) + "\n\n" + branchy("eleven", 11) + "\n\n" + branchy("nine", 9), 640)},
     {}, True, STATEMENTS,
     [f("growth", "src/t.py:1", "", "file_lines", 640, "medium", "was 620"),
      f("growth", "src/t.py:1", "tally", "statements", 32, "high", "was 30"),
      f("limit", "src/t.py:36", "eleven", "branches", 11, "low")]),
    ("params", {}, {"src/m.py": MIX}, {}, True, STATEMENTS, [f("limit", "src/m.py:1", "mix", "params", 8, "high")]),
    ("params allowed in the brief", {}, {"src/m.py": MIX}, {"allow": [ALLOW]}, False, STATEMENTS, []),
    # only the brief allows: a comment naming the limit changes nothing
    ("params noted in a comment", {}, {"src/m.py": MIX.replace("):\n", "):  # measure: allow params 8\n", 1)}, {},
     True, STATEMENTS, [f("limit", "src/m.py:1", "mix", "params", 8, "high")]),
    ("forbidden in python", LOGGED, {"src/app.py": LOGGED["src/app.py"] + "\n\ndef shout():\n    print(2)\n"}, {},
     True, ("forbidden",), [f("forbidden", "src/app.py:9", "log", "forbid", 1, "high", "matches print\\(: log through log()")]),
    ("forbidden in shell", LOGGED, {"tools/run.sh": "set -e\nprint(1)\n"}, {}, True, ("forbidden",),
     [f("forbidden", "tools/run.sh:2", "log", "forbid", 1, "high", "matches print\\(: log through log()")]),
    ("forbidden inside its own helper", LOGGED, {"src/log.py": "def log(x):\n    print(x)\n    return x\n"}, {},
     False, ("forbidden",), []),
    ("forbidden only quoted", LOGGED,
     {"src/app.py": LOGGED["src/app.py"] + "\n\ndef shout():\n    # print(2)\n    return 'print(2)'\n"}, {}, False,
     ("forbidden",), []),
    ("tests are not measured", {}, {"tests/test_x.py": function("test_long", 40), "x_test.go": GO_TEST}, {}, False,
     ALL, []),
    ("other languages: duplicates and forbidden only", {HELPERS: json.dumps({"helpers": [LOG]})},
     {"web/page.php": f"<?php\n{PAGE}\nprint($row);\n{PAGE}"}, {}, True, ALL,
     [f("duplicate", "web/page.php:12", "", "duplicate_lines", 8, "low", "same as web/page.php:2"),
      f("forbidden", "web/page.php:11", "log", "forbid", 1, "high", "matches print\\(: log through log()")]),
    ("residue", {}, {"src/r.py": RESIDUE}, {}, True, ("residue",),
     [f("residue", "src/r.py:12", "after_return", "unreachable", 1, "high"),
      f("residue", "src/r.py:16", "commented", "commented_code", 1, "medium"),
      f("residue", "src/r.py:21", "fetch", "forwarding", 1, "medium"),
      f("residue", "src/r.py:25", "load_old", "old_name", 1, "medium"),
      f("residue", "src/r.py:6", "unused_local", "unused_local", 1, "high")]),
    ("boundary", STORE, {"src/app.py": APP}, {}, True, ("boundary",),
     [f("boundary", "src/app.py:2", "", "outside_import", 1, "medium", "store" + CLEAR),
      f("boundary", "src/app.py:3", "", "outside_import", 1, "medium", "contract" + CLEAR),
      f("boundary", "src/app.py:4", "", "outside_import", 1, "medium", "helper" + CLEAR),
      f("boundary", "src/app.py:5", "", "private_import", 1, "high", "store._secret"),
      f("boundary", "src/app.py:9", "_local", "private_attribute", 1, "high", "store._cache")]),
    ("boundary of plan contracts", STORE, TRUSTED, {"existing": CONTRACT_API}, False, ("boundary",),
     [f("boundary", "src/app.py:1", "", "outside_import", 1, "medium", "store" + CLEAR)]),
    ("dense code", {}, {"src/d.py": DENSE}, {}, False, ("dense",),
     [f("dense", "src/d.py:2", "dense", "flatten_fors", 1, "low"),
      f("dense", "src/d.py:3", "dense", "comprehension_fors", 1, "medium"),
      f("dense", "src/d.py:4", "dense", "comprehension_fors", 1, "medium"),
      f("dense", "src/d.py:5", "dense", "comprehension_fors", 1, "medium"),
      f("dense", "src/d.py:6", "dense", "nested_conditional", 1, "medium")]),
    ("duplicate of 12 lines", {"src/a.py": chain("tally", "t", 12)}, {"src/b.py": chain("count", "u", 12, 100)}, {},
     False, DUP, [f("duplicate", "src/b.py:2", "", "duplicate_lines", 12, "medium", "same as src/a.py:2")]),
    ("duplicate of 30 lines", {"src/a.py": chain("tally", "t", 30)}, {"src/b.py": chain("count", "u", 30, 100)}, {},
     False, DUP, [f("duplicate", "src/b.py:2", "", "duplicate_lines", 30, "medium", "same as src/a.py:2")]),
    ("duplicate between new files", {}, {"src/x.py": chain("one", "a", 12), "src/y.py": chain("two", "b", 12, 50)}, {},
     False, DUP, [f("duplicate", "src/y.py:2", "", "duplicate_lines", 12, "medium", "same as src/x.py:2")]),
    ("different calls", {"src/a.py": OPTIONS}, {"src/b.py": OPTIONS.replace("add_", "set_")}, {}, False, DUP, []),
    ("short repeat", {"src/a.py": chain("tally", "t", 5)}, {"src/b.py": chain("count", "u", 5, 100)}, {}, False, DUP,
     []),
    ("imports and brackets", {"web/a.txt": MARKS}, {"web/b.txt": MARKS}, {}, False, DUP, []),
    ("duplicate in php", {"web/a.php": f"<?php\n{PAGE}"}, {"web/b.php": "<?php\n" + PAGE.replace(" . ", ".  ")}, {},
     False, DUP, [f("duplicate", "web/b.php:1", "", "duplicate_lines", 9, "low", "same as web/a.php:1")]),
    # generated data repeats its keys: a JSON table copied twice is no duplicate finding
    ("data tables", {"data/a.json": f"[\n{ROWS}]\n"}, {"data/b.json": f"[\n{ROWS}]\n"}, {}, False, DUP, []),
    ("candidate", {"src/conf.py": "def read_config(path):\n    return open(path).read()\n"},
     {"src/load.py": "def load_config(path):\n    return path.strip()\n"}, {}, False, CAND,
     [f("candidate", "src/load.py:1", "load_config", "candidate", 1, "low", "src/conf.py:read_config")]),
    # a last word three files share is a convention: a new `main` or `*_of` beside them names no candidate
    ("convention", {f"src/s{i}.py": f"def main(argv):\n    return {i}\n\n\ndef key_of(row):\n    return row[{i}]\n"
                    for i in range(3)},
     {"src/new.py": "def main(argv):\n    return 9\n\n\ndef name_of(row):\n    return row.name\n"}, {}, False, CAND, []),
    ("old code compared", OLD_CODE, REWRITE, {}, False, ("duplicate", "candidate"),
     [f("candidate", "src/b.py:16", "load_config", "candidate", 1, "low", "src/old.py:read_config"),
      f("duplicate", "src/b.py:2", "", "duplicate_lines", 12, "medium", "same as src/old.py:2")]),
    # a function moved to another file, edited on the way, is not a candidate for its own old place
    ("moved", {"src/old.py": "def read_config(path):\n    return open(path).read()\n"},
     {"src/old.py": "VERSION = 1\n", "src/new.py": "def read_config(path):\n    return open(path).read().strip()\n"},
     {}, False, ("candidate",), []),
    # build.json's reference globs: old code kept beside its rewrite is no duplicate or candidate source
    ("old code in reference", {**OLD_CODE, "docs/plan/build.json": json.dumps({"reference": ["src/old.py"]})},
     REWRITE, {}, False, ("duplicate", "candidate"), []),
    ("not provided", {}, RATES, {}, False, ("unreferenced",),
     [f("unreferenced", "src/rates.py:1", "set_rates", "references", 0, "low")]),
    # a function the stage provides is for a later stage
    ("provided", {}, RATES, {"provides": [RATE]}, False, ("unreferenced",), []),
    ("defaulted", {}, DEFAULTED, {}, False, ("residue",),
     [f("residue", "src/rates.py:1", "set_rates", "unused_default", 1, "medium")]),
    # Klass(...) calls Klass.__init__
    ("constructor passes the default", {}, CONSTRUCTED, {}, False, ("residue",), []),
    ("constructor leaves the default", {}, {**CONSTRUCTED, "src/use.py": CONSTRUCTED["src/use.py"].replace(", 0.5", "")},
     {}, False, ("residue",), [f("residue", "src/rates.py:2", "Rates.__init__", "unused_default", 1, "medium")]),
    # a scaffold stage's mock bodies ignore their parameters and wait for callers
    ("internals mock", {}, SCAFFOLD, {}, False, ("residue", "unreferenced"),
     # once for each of its two parameters
     [f("residue", "src/mock.py:1", "scaffold", "unused_param", 1, "medium")] * 2 + [
      f("unreferenced", "src/mock.py:1", "scaffold", "references", 0, "low")]),
    ("scaffold mock", {}, SCAFFOLD, {"kind": "skeleton+interfaces"}, False, ("residue", "unreferenced"), []),
    ("scaffold default", {}, DEFAULTED, {"kind": "skeleton"}, False, ("residue",), []),
    # build.json's fail_level medium makes a medium finding high, so the gate fails on it
    ("medium", {}, {"src/d.py": "def pick(a, b):\n    return 1 if a else 2 if b else 3\n"}, {}, False, ("dense",),
     [f("dense", "src/d.py:2", "pick", "nested_conditional", 1, "medium")]),
    ("fail level medium", {"docs/plan/build.json": json.dumps({"fail_level": "medium"})},
     {"src/d.py": "def pick(a, b):\n    return 1 if a else 2 if b else 3\n"}, {}, True, ("dense",),
     [f("dense", "src/d.py:2", "pick", "nested_conditional", 1, "high")]),
    ("returns limit", {}, RETURNS, {}, False, STATEMENTS,
     [f("limit", "src/r.py:1", "five", "returns", 5, "low")]),
    ("returns limit raised", {"docs/plan/build.json": json.dumps({"limits": {"returns": 6}})}, RETURNS, {}, False,
     STATEMENTS, []),
    ("private_returns", {}, {"src/p.py": SPREAD}, {}, False, ("split",),
     [f("split", "src/p.py:1", "_triple", "private_returns", 1, "medium")]),
    ("go returns", {}, {"src/r.go": GO_RETURNS}, {"marks": GO}, False, ("limit", "growth", "split"),
     [f("limit", "src/r.go:3", "Five", "returns", 5, "low"),
      f("split", "src/r.go:7", "three", "private_returns", 1, "medium")]),
    ("module body", {}, {"src/script.py": SCRIPT, "src/constants.py": CONSTANTS}, {}, False, STATEMENTS,
     [f("limit", "src/script.py:1", "<module>", "statements", 26, "low")]),
    # the class body's branches leave out its method's, which is measured as before
    ("class body", {}, {"src/modes.py": MODES}, {}, False, STATEMENTS,
     [f("limit", "src/modes.py:4", "Modes", "branches", 11, "low")]),
    # a package-level function literal is measured as the file's `<package>` body
    ("go package body", {}, {"src/t.go": GO_TABLE}, {"marks": GO}, False, STATEMENTS,
     [f("limit", "src/t.go:1", "<package>", "branches", 11, "low")]),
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


def test_plan_contracts_are_importable(tmp_path):
    # a contract an earlier stage of the plan provides counts as existing: its non-test files may be imported
    store = {"kind": "function", "name": "store.load", "shape": "load() -> int", "used_by": ["01.2"]}
    first = {"files": [{"path": "lib/store.py"}, {"path": "tests/test_store.py"}], "provides": [store], "uses": []}
    second = {"files": [{"path": "src/app.py"}], "provides": [], "uses": ["store.load"]}
    write(tmp_path, {"plan.json": json.dumps({"existing": [], "phases": [{"phase": "01", "dir": "01-demo"}]}),
                     "01-demo/01.1.json": json.dumps({"brief": first, "record": {}}),
                     "01-demo/01.2.json": json.dumps({"brief": second, "record": {}})})
    existing = measure.plan_existing(str(tmp_path))
    assert existing == [{"name": "store.load", "path": "lib/store.py"}]
    assert measure.stage_scope(second, existing)["contract_paths"] == ["lib/store.py"]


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


def test_returns_own_function():
    # a return belongs to the function that holds it: a nested function's tuple does not count toward its parent
    counts = measure.python_counts("def f():\n    def g():\n        return 1, 2, 3, 4, 5, 6\n    return\n")
    assert counts["functions"]["f"]["returns"] == 0
    assert measure.python_counts("def g():\n    return 1, 2, 3, 4, 5, 6\n")["functions"]["g"]["returns"] == 6


def test_gate_checks_print_and_fail(tmp_path):
    """build-check checks, in this process: each check echoed as it runs, the stage's change measured, each finding
    printed, exit 1 on a high one."""
    phase = "docs/plan/01-demo"
    stage = {"brief": {"revision": 1, "title": "t", "kind": "internals", "order": "first",
                       "files": [{"path": p, "action": "edit", "role": "r", "lines": "under 30"}
                                 for p in ("src/report.py", "web/page.php")],
                       "provides": [], "uses": [], "goal": "g", "context": {"builds_on": [], "code_read": [], "design": []},
                       "behaviour": [], "external_inputs": [], "tests": [], "done_when": ["d"], "checks": ["true"],
                       "out_of_scope": [], "model_basis": dict.fromkeys("JRCKPVS", 0)}, "record": {}}
    plan = {"format": 2, "description": "d", "goal": "g", "why": "w", "size": {"verdict": "full", "evidence": ["e"]},
            "outcomes": [], "decisions": [], "existing": [],
            "phases": [{"phase": "01", "dir": "01-demo", "name": "Demo", "kind": "code", "depends_on": []}]}
    phase_json = {"brief": {"role": "r", "why": "w", "how": "h", "before": "b", "after": "a", "assumptions": [],
                            "test_budget": "1 s", "notes": []}, "record": {}}
    committed(tmp_path, {"docs/plan/plan.json": json.dumps(plan), f"{phase}/phase.json": json.dumps(phase_json),
                         f"{phase}/01.1.json": json.dumps(stage)})

    def gate(*args):
        # the phase folder is relative to the working directory, as the driver runs build-check in the repository
        err = io.StringIO()
        with contextlib.chdir(tmp_path), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = build_check.main(list(args))
        assert code != 2, err.getvalue()
        assert "[check-01.1-script] $ true" in err.getvalue().splitlines()
        return code, [x.removeprefix("[measure-01.1-script] ") for x in err.getvalue().splitlines()
                      if x.startswith("[measure-01.1-script] ")]
    with contextlib.chdir(tmp_path), contextlib.redirect_stdout(io.StringIO()):
        assert build_check.main(["start", phase]) == 0
    write(tmp_path, {"src/report.py": function("build_report", 40), "web/page.php": "<?php\necho 1;\n"})
    code, lines = gate("checks", phase, "01.1")
    findings = [json.loads(x) for x in lines if x.startswith("{")]
    assert code == 1 and "not measured: web/page.php" in lines
    assert {"kind": "limit", "file": "src/report.py", "name": "build_report", "metric": "statements", "value": 40,
            "limit": 25, "level": "high"}.items() <= next(x for x in findings if x["metric"] == "statements").items()
    write(tmp_path, {"src/report.py": function("build_report", 5)})
    assert gate("checks", phase, "01.1")[0] == 0


@pytest.mark.parametrize("imported, user, lines", [
    pytest.param("from .m import f as f", "import x\n\nx.measurer.f()\n", [], id="re-export used elsewhere"),
    pytest.param("from .m import f", "import x\n\nx.measurer.f()\n", [2], id="plain import used elsewhere"),
])
def test_only_an_explicit_reexport_counts_other_files_references(tmp_path, imported, user, lines):
    committed(tmp_path, {"pkg/__init__.py": "X = 1\n", "pkg/m.py": "def f():\n    return 1\n"})
    write(tmp_path, {"pkg/__init__.py": f"X = 1\n{imported}\n", "user.py": user})
    result = measure.measure(str(tmp_path), "HEAD", ["pkg/__init__.py"], load_settings(str(tmp_path), None),
                             {"allow": [], "contract_paths": []})
    assert [x["line"] for x in result["findings"] if x["kind"] == "unreferenced"] == lines
