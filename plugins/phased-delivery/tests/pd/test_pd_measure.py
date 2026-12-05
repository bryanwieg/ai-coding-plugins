"""The cases of tests/test_measure.py against pd.measure: each case's findings equal today's measure.py's."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

import pd.measure

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
_spec = importlib.util.spec_from_file_location("measure", SCRIPTS / "measure.py")
old = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(old)

HELPERS = ".phased-delivery/helpers.json"
LOG = {"name": "log", "rules": "log through log()", "forbid": [r"print\("], "interface": {"where": "src/log.py:1",
                                                                                        "shows": "s"}}
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
GO = pytest.mark.skipif(shutil.which("go") is None, reason="go not found")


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
STORE = {"lib/store.py": "def _secret():\n    return 1\n\n\ndef load():\n    return _secret()\n",
         "lib/contract.py": "def api():\n    return 1\n", "lib/helper.py": "def fmt(x):\n    return str(x)\n"}
APP = ("import json\nimport store\nfrom contract import api\nfrom helper import fmt\nfrom store import _secret\n\n\n"
       "def _local():\n    return store._cache\n\n\ndef main():\n    return json.dumps([api(), fmt(1), _secret(), _local()])\n")
DECLARED = ({"helpers": [{"name": "fmt", "rules": "r", "forbid": [], "interface": {"where": "lib/helper.py:1"}}],
             "limits": {}}, {"allow": [], "contract_paths": ["lib/contract.py"]})
COUNTED = ("class K:\n    def branchy(self, a, *rest, b=1, **more):\n        \"\"\"Doc.\"\"\"\n        with open(a) as f:\n"
           "            if a:\n                x = 1\n            elif b:\n                x = 2\n"
           "        def inner():\n            return x\n        return inner\n\n\n"
           "def dense(phases, a, b):\n    flat = [s for ph in phases for s in ph.stages]\n"
           "    kept = [s for ph in phases for s in ph.stages if s]\n    pick = 1 if a else 2 if b else 3\n"
           "    for x in a:\n        while x:\n            try:\n                x -= 1\n"
           "            except ValueError:\n                pass\n    return flat, kept, pick\n")
RESIDUE = ("def get(url):\n    return url\n\n\ndef unused_local():\n    spare = 1\n    return 2\n\n\n"
           "def after_return():\n    return 1\n    print(2)\n\n\n"
           "def commented():\n    # total = count(rows)\n    # return total\n    return 0\n\n\n"
           "def fetch(url):\n    return get(url)\n\n\ndef load_old():\n    return 3\n")
GO_RESIDUE = ("package r\n\nfunc get(url string) string {\n\treturn url\n}\n\nfunc afterReturn() int {\n\treturn 1\n"
              "\tprintln(2)\n}\n\nfunc commented() int {\n\t// total := count(rows)\n\t// return total\n\treturn 0\n}\n\n"
              "func fetch(url string) string {\n\treturn get(url)\n}\n\nvar Fetch = fetch\n\n"
              "func unusedParam(a int, b int) int {\n\treturn a\n}\n")
GO_LONG = ("package report\n\nfunc BuildReport(err error) error {\n" + "".join(f"\tfmt.Println({i})\n" for i in range(39))
           + "\tif err != nil {\n\t\treturn err\n\t}\n\treturn nil\n}\n")
RATES = {"src/rates.py": "def set_rates(path, rate):\n    return path, rate\n"}
RATE = {"kind": "function", "name": "rates.set_rates", "shape": "set_rates(path: str, rate: float) -> tuple",
        "used_by": []}
# (id, base {path: text}, change {path: text}, extras: brief keys, direct measure() arguments, marks)
CASES = [
    ("long", {}, {"src/report.py": function("build_report", 40)}, {}),
    ("go_long", {}, {"src/report.go": GO_LONG}, {"marks": GO}),
    ("go_residue", {}, {"src/r.go": GO_RESIDUE}, {"marks": GO}),
    ("orphan", {"src/helpers.py": "def fmt(x):\n    return str(x)\n",
                "src/app.py": "from helpers import fmt\n\n\ndef main():\n    return fmt(1)\n",
                "tests/test_helpers.py": "from helpers import fmt\n\n\ndef test_fmt():\n    assert fmt(1) == '1'\n"},
     {"src/app.py": "def main():\n    return str(1)\n"}, {}),
    ("grown", {"src/t.py": function("tally", 30)}, {"src/t.py": function("tally", 32)}, {}),
    ("changed", {"src/t.py": function("tally", 30)}, {"src/t.py": function("tally", 30).replace("(3)", "(-3)")}, {}),
    ("shrunk", {"src/t.py": function("tally", 30)}, {"src/t.py": function("tally", 27)}, {}),
    ("spec_defaults", {"src/t.py": padded(function("tally", 30) + "\n\n", 620)},
     {"src/t.py": padded(function("tally", 32) + "\n\n" + branchy("eleven", 11) + "\n\n" + branchy("nine", 9), 640)},
     {}),
    ("params", {}, {"src/m.py": MIX}, {}),
    ("allowed", {}, {"src/m.py": MIX}, {"allow": [ALLOW]}),
    ("forbidden_py", LOGGED, {"src/app.py": LOGGED["src/app.py"] + "\n\ndef shout():\n    print(2)\n"}, {}),
    ("forbidden_sh", LOGGED, {"tools/run.sh": "set -e\nprint(1)\n"}, {}),
    ("forbidden_own", LOGGED, {"src/log.py": "def log(x):\n    print(x)\n    return x\n"}, {}),
    ("forbidden_quoted", LOGGED, {"src/app.py": LOGGED["src/app.py"] + "\n\ndef shout():\n    # print(2)\n"
                                                                       "    return 'print(2)'\n"}, {}),
    ("tests", {}, {"tests/test_x.py": function("test_long", 40), "x_test.go": "package x\n"}, {}),
    ("php", {HELPERS: json.dumps({"helpers": [LOG]})}, {"web/page.php": f"<?php\n{PAGE}\nprint($row);\n{PAGE}"}, {}),
    ("residue", {}, {"src/r.py": RESIDUE}, {}),
    ("boundary", STORE, {"src/app.py": APP}, {"direct": DECLARED}),
    ("counted", {}, {"src/c.py": COUNTED}, {}),
    ("dup_12", {"src/a.py": chain("tally", "t", 12)}, {"src/b.py": chain("count", "u", 12, 100)}, {}),
    ("dup_30", {"src/a.py": chain("tally", "t", 30)}, {"src/b.py": chain("count", "u", 30, 100)}, {}),
    ("dup_untracked", {}, {"src/x.py": chain("one", "a", 12), "src/y.py": chain("two", "b", 12, 50)}, {}),
    ("dup_called", {"src/a.py": OPTIONS}, {"src/b.py": OPTIONS.replace("add_", "set_")}, {}),
    ("dup_short", {"src/a.py": chain("tally", "t", 5)}, {"src/b.py": chain("count", "u", 5, 100)}, {}),
    ("dup_php", {"web/a.php": f"<?php\n{PAGE}"}, {"web/b.php": "<?php\n" + PAGE.replace(" . ", ".  ")}, {}),
    ("dup_data", {"data/a.json": f"[\n{ROWS}]\n"}, {"data/b.json": f"[\n{ROWS}]\n"}, {}),
    ("candidate", {"src/conf.py": "def read_config(path):\n    return open(path).read()\n"},
     {"src/load.py": "def load_config(path):\n    return path.strip()\n"}, {}),
    ("convention", {f"src/s{i}.py": f"def main(argv):\n    return {i}\n\n\ndef key_of(row):\n    return row[{i}]\n"
                    for i in range(3)},
     {"src/new.py": "def main(argv):\n    return 9\n\n\ndef name_of(row):\n    return row.name\n"}, {}),
    ("unprovided", {}, RATES, {}),
    ("provided", {}, RATES, {"provides": [RATE]}),
    ("scaffold", {}, RATES, {"kind": "skeleton"}),
    ("fail_level", {"docs/plan/build.json": json.dumps({"fail_level": "medium"})}, {"src/m.py": MIX}, {}),
    ("reference", {HELPERS: json.dumps({"reference": ["old/*"]}), "old/m.py": function("f", 8)},
     {"src/m.py": function("g", 8)}, {}),
]


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV}, capture_output=True, check=True)


def write(repo, texts):
    for path, text in texts.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)


@pytest.mark.parametrize("base,change,extra", [pytest.param(*c[1:], id=c[0], marks=c[3].get("marks", ())) for c in CASES])
def test_measure_cases(tmp_path, monkeypatch, base, change, extra):
    monkeypatch.syspath_prepend(str(SCRIPTS))  # measure.py's scaffold rule loads stage_shape.py, which imports load
    git(tmp_path, "init", "-q")
    write(tmp_path, {**base, "docs/plan/plan.json": "{}"})
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    write(tmp_path, change)
    brief = {"kind": extra.get("kind", "internals"), "files": [{"path": p} for p in change], "uses": [],
             "provides": extra.get("provides", []), "allow": extra.get("allow", [])}
    args = (str(tmp_path), "HEAD", str(tmp_path / "docs/plan"), [], brief, [])
    assert pd.measure.measure_stage(*args) == old.measure_stage(*args)
    if "direct" in extra:
        direct = (str(tmp_path), "HEAD", list(change), *extra["direct"])
        assert pd.measure.measure(*direct) == old.measure(*direct)
    for path in (p for p in change if p.endswith(".py")):
        assert pd.measure.python_counts(change[path]) == old.python_counts(change[path])


def test_plan_existing(tmp_path):
    spec = importlib.util.spec_from_file_location("old_measure_tests", SCRIPTS.parent / "tests" / "test_measure.py")
    cases = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cases)
    cases.test_plan_contracts_are_importable(tmp_path)  # writes its plan into tmp_path
    assert pd.measure.plan_existing(str(tmp_path)) == old.plan_existing(str(tmp_path))
    assert {"name": "store.load", "path": "lib/store.py"} in pd.measure.plan_existing(str(tmp_path))


def test_gate_trusts_plan(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    git(tmp_path, "init", "-q")
    write(tmp_path, {**STORE, "docs/plan/plan.json": "{}"})
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "base")
    write(tmp_path, {"src/app.py": "import store\nfrom contract import api\n\n\ndef main():\n    return api(), store.load()\n",
                     "src/rates.py": "def set_rates(path, rate=1.0):\n    return path, rate\n"})
    existing = [{"name": "contract.api", "path": "lib/contract.py"}]

    def gated(path, kind):
        brief = {"kind": kind, "files": [{"path": path}], "uses": [], "provides": [], "allow": []}
        args = (str(tmp_path), "HEAD", str(tmp_path / "docs/plan"), [], brief, existing)
        assert pd.measure.measure_stage(*args) == old.measure_stage(*args)
        return [(f["metric"], f["detail"]) for f in pd.measure.measure_stage(*args)["findings"]
                if f["kind"] in ("boundary", "residue")]

    assert gated("src/app.py", "internals") == [
        ("outside_import", "store: list its contract in the stage's uses or in plan.json existing")]
    assert gated("src/rates.py", "internals") == [("unused_default", "")]
    assert gated("src/rates.py", "skeleton") == []
