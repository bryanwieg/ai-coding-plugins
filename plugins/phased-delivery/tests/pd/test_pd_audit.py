"""O4: python3 -m pd.cli.audit prints the report audit.py printed, reviews included, and exits as it did; the old
reports are captured."""
import json
import os
from pathlib import Path
import subprocess
import sys

from pd.cli import audit as audit_cli
from pd.measure.helper_candidates import helper_candidates

TESTS = Path(__file__).resolve().parents[1]
PLUGIN = TESTS.parent
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
LONG = "def build_report(rows):\n" + "".join(f"    rows.step{i}()\n" for i in range(60))
FILES = {"src/report.py": "import requests\n\n\n" + LONG + "\n\nbuild_report(requests.get('x'))\n",
         "src/tools.py": "def alpha():\n    return 1\n\n\ndef beta():\n    return 2\n\n\ndef gamma():\n    return 3\n",
         "src/main.py": "from tools import alpha, beta, gamma\n\nprint(alpha(), beta(), gamma())\n",
         "tests/test_report.py": LONG.replace("build_report", "test_long"),
         "README.md": "notes\n"}
REVIEW = {"findings": [{"type": "structure", "kind": "split", "level": None, "severity": "should-fix",
                        "stage": "phase", "file": "src/report.py", "line": 4, "action": "fix", "size": "stage",
                        "fix_paths": ["src/report.py"], "removes": [],
                        "evidence": "statements 60; moving steps 30-59 out reaches 30"}], "verdict": "ready",
          "handoff": [], "process": None}
MANY = {"src/many.py": "".join(f"def f{i:02d}(x):\n    return x * {i}\n\n\n" for i in range(12))}
# a suggestion, a failed pass, no structured report and an empty review file, for the top two hotspots
STEPS = [{"structured": REVIEW}, {"exit": 1}, {},
         {"files": {".audit-reviews/02-reuse.json": json.dumps({"findings": [], "verdict": "ready"})}}]


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV}, capture_output=True,
                          text=True, check=True).stdout


def pd_audit(*argv):
    result = subprocess.run([sys.executable, "-m", "pd.cli.audit", *argv], check=False, capture_output=True, text=True,
                            env={**os.environ, "PYTHONPATH": str(PLUGIN)})
    return result.returncode, result.stdout


def fake_claude(tmp_path, monkeypatch):
    """A fake claude first on PATH, answering STEPS anew before each run."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "claude").write_text(f'#!/bin/sh\nexec sh "{TESTS / "fake-claude.sh"}" "$@"\n')
    (bin_dir / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    plan = tmp_path / "steps.json"
    monkeypatch.setenv("FAKE_CLAUDE_PLAN", str(plan))

    def reset():
        plan.write_text(json.dumps(STEPS))
        Path(f"{plan}.calls").unlink(missing_ok=True)
    return reset


# audit.py's reports of the repository below: the report.py hotspot, the nine many.py hotspots after it, the findings
HEAD = ("# Audit\n\n## Hotspots\n\n1. `src/report.py:4` build_report score 9\n"
        "   - high limit line 4 build_report: statements 60/25\n")
LISTED = "".join(f"{i + 2}. `src/many.py:{4 * i + 1}` f{i:02d} score 1\n"
                 f"   - low unreferenced line {4 * i + 1} f{i:02d}: references 0/1\n" for i in range(9))
FINDINGS = ("\n## Findings\n\n### src/many.py\n\n"
            + "".join(f"- low unreferenced line {4 * i + 1} f{i:02d}: references 0/1\n" for i in range(12))
            + "\n### src/report.py\n\n- high limit line 4 build_report: statements 60/25\n\n## Not measured\n\nnone\n"
            "\n## Helper candidates\n\nnone\n")
REVIEWED = ("   - structure suggestion: split line 4: statements 60; moving steps 30-59 out reaches 30\n"
            "   - reuse: not reviewed (exit 1)\n2. `src/many.py:1` f00 score 1\n"
            "   - low unreferenced line 1 f00: references 0/1\n"
            "   - structure: not reviewed (no valid structured report: must be object, got NoneType)\n")


def committed(repo, texts):
    for path, text in texts.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")


SC2086 = "warning: Double quote to prevent globbing and word splitting. [SC2086]"


def test_audit_lints_matching_files(tmp_path, monkeypatch):
    repo, marker, bin_dir = tmp_path / "r", tmp_path / "started", tmp_path / "bin"
    linters = [{"files": "*.sh", "command": ["shellcheck", "-f", "gcc"]}]
    committed(repo, {".phased-delivery/helpers.json": json.dumps({"linters": linters}), "README.md": "notes\n",
                     "tools/run.sh": "#!/bin/sh\necho $1\n"})
    bin_dir.mkdir()
    (bin_dir / "shellcheck").write_text(f"#!/bin/sh\ntouch '{marker}'\necho 'tools/run.sh:2:6: {SC2086}'\nexit 1\n")
    (bin_dir / "shellcheck").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    status, out = pd_audit("--repo", str(repo))
    assert status == 0 and "### tools/run.sh\n\n- medium lint line 2: shellcheck 1/0" in out
    assert "## Not measured\n\nnone\n" in out
    marker.unlink()
    status, out = pd_audit("--repo", str(repo), "--no-lint")
    assert status == 0 and " lint line " not in out and not marker.exists()
    assert "## Not measured\n\nnone\n" in out


DRAFT = '{"name": "log", "rules": "", "interface": {"where": "lib/log.py:1", "shows": ""}}'


def test_audit_lists_helper_candidates(tmp_path):
    repo = tmp_path / "r"
    named = {"name": "named", "rules": "log through it", "forbid": [],
             "interface": {"where": "lib/named.py:1", "shows": "named.write(text)"}}
    registry = {"helpers": [named], "reference": ["lib/old.py"]}
    lib = {f"lib/{m}.py": "def write(text):\n    return text\n" for m in ("log", "named", "old")}
    users = {"a/x.py": "from lib import log, named, old\n\nlog.write(named.write(old.write('x')))\n",
             "b/y.py": "import lib.log\nimport lib.named\nimport lib.old\n\n"
                       "lib.log.write(lib.named.write(lib.old.write('y')))\n",
             "c/z.py": "from lib.log import write\nfrom lib.named import write as w\nfrom lib.old import write as o\n\n"
                       "write(w(o('z')))\n"}
    committed(repo, {".phased-delivery/helpers.json": json.dumps(registry), **lib, **users})
    status, out = pd_audit("--repo", str(repo))
    candidates = out[out.index("## Helper candidates"):]
    assert status == 0 and "### lib/log.py" in candidates and "a/x.py, b/y.py, c/z.py" in candidates
    assert DRAFT in candidates
    assert "### lib/named.py" not in out and "### lib/old.py" not in candidates


def candidates(tmp_path, texts, settings=None):
    """helper_candidates of the texts, written under tmp_path and all listed."""
    for path, text in texts.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    return helper_candidates(str(tmp_path), sorted(texts), settings or {"helpers": []})


def modules(tmp_path, texts, settings=None):
    return {c["module"]: c["importers"] for c in candidates(tmp_path, texts, settings)}


def test_helper_candidates_python_imports(tmp_path):
    users = {"a/x.py": "from lib import log\n", "b/y.py": "import lib.log\n", "c/z.py": "from lib import log\n",
             "d/w.py": "import os\nimport json.decoder\n", "e/v.py": "import os\n", "f/u.py": "import json.decoder\n"}
    found = modules(tmp_path / "1", {"lib/log.py": "", "lib/__init__.py": "", "os.py": "", "json/decoder.py": "",
                                     **users})
    assert found == {"lib/log.py": ["a/x.py", "b/y.py", "c/z.py"]}
    fallback = {"lib/__init__.py": "", **{f"{d}/m.py": "from lib import log\n" for d in "abc"}}
    assert modules(tmp_path / "2", fallback) == {"lib/__init__.py": ["a/m.py", "b/m.py", "c/m.py"]}


def test_helper_candidates_ambiguous_name(tmp_path):
    users = {f"{d}/m.py": "import util\n" for d in "cde"}
    assert modules(tmp_path, {"a/util.py": "", "b/util.py": "", **users}) == {}


def test_helper_candidates_threshold(tmp_path):
    two = {"lib/log.py": "", "a/x.py": "import lib.log\n", "b/y.py": "from lib import log\n",
           "lib/own.py": "import lib.log\n", "tests/test_log.py": "import lib.log\n"}
    assert modules(tmp_path / "1", two) == {}
    found = candidates(tmp_path / "2", {**two, "c/z.py": "from lib.log import write\n"})
    assert found == [{"module": "lib/log.py", "importers": ["a/x.py", "b/y.py", "c/z.py"],
                      "draft": {"name": "log", "rules": "", "interface": {"where": "lib/log.py:1", "shows": ""}}}]


GO_MOD = "module example.com/app\n\ngo 1.22\n"
GO_USER = 'package {}\n\nimport (\n\t"fmt"\n\t"example.com/app/pkg/log"\n)\n'


def test_helper_candidates_exclusions(tmp_path):
    lib = {f"lib/{m}.py": "" for m in ("log", "named", "old")}
    users = {f"{d}/m.py": "from lib import log, named, old\n" for d in "abc"}
    go = {"go.mod": GO_MOD, "pkg/log/b.go": "package log\n", "pkg/log/a.go": "package log\n",
          **{f"{d}/m.go": GO_USER.format(d) for d in "abc"}}
    helper = {"name": "named", "rules": "", "forbid": [], "interface": {"where": "lib/named.py:1", "shows": ""}}
    gohelper = {**helper, "name": "golog", "interface": {"where": "pkg/log/b.go:1", "shows": ""}}
    settings = {"helpers": [helper, gohelper], "reference": ["lib/old.py"]}
    assert list(modules(tmp_path / "1", {**lib, **users, **go}, settings)) == ["lib/log.py"]
    assert list(modules(tmp_path / "2", {**lib, **users, **go})) == ["lib/log.py", "lib/named.py", "lib/old.py",
                                                                    "pkg/log"]


def test_helper_candidates_go_package(tmp_path):
    users = {"a/m.go": GO_USER.format("a"), "b/m.go": 'package b\n\nimport "example.com/app/pkg/log"\n',
             "c/m.go": 'package c\n\nimport (\n\tl "example.com/app/pkg/log"\n)\n',
             "d/m.go": 'package d\n\nimport l "example.com/app/pkg/log"\n',
             "pkg/log/z.go": "package log\n", "pkg/log/c.go": "package log\n", "pkg/log/a_test.go": "package log\n"}
    found = candidates(tmp_path / "1", {"go.mod": GO_MOD, **users})
    assert found == [{"module": "pkg/log", "importers": ["a/m.go", "b/m.go", "c/m.go", "d/m.go"],
                      "draft": {"name": "log", "rules": "", "interface": {"where": "pkg/log/c.go:1", "shows": ""}}}]
    assert candidates(tmp_path / "2", users) == []


def test_matches_audit(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    committed(repo, {**FILES, **MANY})
    status = git(repo, "status", "--porcelain", "--ignored")
    available = tmp_path / "available.json"  # the fixture table's only offered row is the pass pick
    available.write_text(json.dumps({"tool": "claude-code", "subagent_model_choice": "allowed",
                                     "models": [{"id": "gpt-9-sol", "efforts": ["high"], "match": "Model C"}]}))
    reset = fake_claude(tmp_path, monkeypatch)
    review = ("--review", "--available", str(available), "--table", str(TESTS / "fixtures" / "models.json"))
    cases = [((), (0, HEAD + LISTED + FINDINGS)), (("--hotspots", "1"), (0, HEAD + FINDINGS)),
             (("--out", str(tmp_path / "report.md")), (0, HEAD + LISTED + FINDINGS)),
             (("--out", str(repo / "report.md")), (2, "")), (("--review",), (2, "")),
             (("--hotspots", "2", *review), (0, HEAD + REVIEWED + FINDINGS))]
    for args, expected in cases:
        reset()
        assert pd_audit("--repo", str(repo), *args) == expected, args
    assert git(repo, "status", "--porcelain", "--ignored") == status


def test_not_a_repository(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.setattr(sys, "argv", ["audit.py"])
    for repo in (tmp_path, tmp_path / "nope"):
        assert audit_cli.main(["--repo", str(repo)]) == 2
        captured = capsys.readouterr()
        assert (captured.out, captured.err) == ("", f"audit.py: --repo {repo} is not in a git repository\n")
