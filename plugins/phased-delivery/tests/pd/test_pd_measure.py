import json
import os
import shutil
import subprocess

import pytest

from pd import measure

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
GO = pytest.mark.skipif(shutil.which("go") is None, reason="go not found")
HELPERS = ".phased-delivery/helpers.json"
LOG = {"name": "log", "rules": "log through log()", "forbid": [r"print\("], "interface": {"where": "src/log.py:1",
                                                                                        "shows": "s"}}


def function(name, statements):
    return f"def {name}():\n" + "".join(f"    print({i})\n" for i in range(statements))


def chain(name, local, n, start=0):
    steps = "".join(f"    {local}{i} = rows.step{i}({local}{i - 1}, {start + i})\n" for i in range(1, n - 1))
    return f"def {name}(rows):\n    {local}0 = rows.first({start})\n{steps}    return {local}{n - 2}\n"


MIX = "def mix(a, b, c, d, e, f, g, h):\n    return a + b + c + d + e + f + g + h\n"
ALLOW = {"where": "src/m.py:mix", "metric": "params", "value": 8, "why": "w", "cites": {"where": "src/m.py:1", "shows": "s"}}
LOGGED = {HELPERS: json.dumps({"helpers": [LOG]}), "src/log.py": "def log(x):\n    return x\n",
          "src/app.py": "from log import log\n\n\ndef main():\n    return log(1)\n", "tools/run.sh": "set -e\n"}
GO_LONG = ("package report\n\nfunc BuildReport(err error) error {\n" + "".join(f"\tfmt.Println({i})\n" for i in range(39))
           + "\tif err != nil {\n\t\treturn err\n\t}\n\treturn nil\n}\n")
GO_TEST = "package x\n\nfunc TestLong(t *testing.T) {\n" + "".join(f"\tt.Log({i})\n" for i in range(40)) + "}\n"
RETURNS = {"src/r.py": "def five(a):\n    return a, a, a, a, a\n\n\ndef four(a):\n    return a, a, a, a\n"}
GO_RETURNS = ("package r\n\nfunc Five() (int, int, int, int, int, error) {\n\treturn 1, 2, 3, 4, 5, nil\n}\n\n"
              "func three() (int, int, int, error) {\n\treturn 1, 2, 3, nil\n}\n\n"
              "func Use() int {\n\ta, _, _, _ := three()\n\treturn a\n}\n")
# _wide broke the rule before the edit, so its change is not reported
SPLIT = ("def _cut({0}):\n    return [{0}]\n\n\ndef _wide(a, b, c, d):\n    return [{0}]\n\n\n"
         "def go(a, b, c, d):\n    return _cut({0}), _wide(a, b, c, d)\n")
STATEMENTS = ("limit", "growth")
DUP = ("duplicate",)
ALL = ("limit", "growth", "orphan", "unreferenced", "residue", "forbidden", "duplicate", "boundary",
       "dense")


def f(kind, where, name, metric, value, level, detail=""):
    return (kind, where, name, metric, value, level, detail)


CASES = [
    ("long function", {}, {"src/report.py": function("build_report", 40)}, {}, True, STATEMENTS,
     [f("limit", "src/report.py:1", "build_report", "statements", 40, "high")]),
    ("go long function", {}, {"src/report.go": GO_LONG}, {"marks": GO}, True, STATEMENTS,
     [f("limit", "src/report.go:3", "BuildReport", "statements", 40, "high")]),
    ("over-limit function shrinks", {"src/t.py": function("tally", 30)}, {"src/t.py": function("tally", 27)}, {},
     False, ALL, []),
    ("params allowed in the brief", {}, {"src/m.py": MIX}, {"allow": [ALLOW]}, False, STATEMENTS, []),
    ("forbidden inside its own helper", LOGGED, {"src/log.py": "def log(x):\n    print(x)\n    return x\n"}, {},
     False, ("forbidden",), []),
    ("tests are not measured", {}, {"tests/test_x.py": function("test_long", 40), "x_test.go": GO_TEST}, {}, False,
     ALL, []),
    ("duplicate between new files", {}, {"src/x.py": chain("one", "a", 12), "src/y.py": chain("two", "b", 12, 50)}, {},
     False, DUP, [f("duplicate", "src/y.py:2", "", "duplicate_lines", 12, "medium", "same as src/x.py:2")]),
    ("returns limit", {}, RETURNS, {}, False, STATEMENTS,
     [f("limit", "src/r.py:1", "five", "returns", 5, "low")]),
    ("edit newly breaks a split rule", {"src/s.py": SPLIT.format("a, b, c")}, {"src/s.py": SPLIT.format("a, b, c, d")},
     {}, False, ("split",), [f("split", "src/s.py:1", "_cut", "private_params", 1, "medium")]),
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
