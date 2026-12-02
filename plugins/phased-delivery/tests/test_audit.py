import importlib.util
import os
from pathlib import Path
import subprocess


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
_spec = importlib.util.spec_from_file_location("audit", SCRIPTS / "audit.py")
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
LONG = "def build_report(rows):\n" + "".join(f"    rows.step{i}()\n" for i in range(60))
FILES = {"src/report.py": "import requests\n\n\n" + LONG + "\n\nbuild_report(requests.get('x'))\n",
         "src/tools.py": "def alpha():\n    return 1\n\n\ndef beta():\n    return 2\n\n\ndef gamma():\n    return 3\n",
         "src/main.py": "from tools import alpha, beta, gamma\n\nprint(alpha(), beta(), gamma())\n",
         "tests/test_report.py": LONG.replace("build_report", "test_long"),
         "README.md": "notes\n"}


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], env={**os.environ, **GIT_ENV}, capture_output=True,
                          text=True, check=True).stdout


def run(repo, *args):
    return subprocess.run(["python3", str(SCRIPTS / "audit.py"), "--repo", str(repo), *args], capture_output=True,
                          text=True)


def finding(level, file, name):
    return {"kind": "limit", "file": file, "line": 1, "name": name, "metric": "statements", "value": 30,
            "limit": 25, "level": level, "detail": ""}


def test_audit_report(tmp_path):
    repo = tmp_path / "r"
    for path, text in FILES.items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(text)
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    draft = "\n\n\n".join(f"def {n}():\n    return 1\n" for n in ("delta", "epsilon", "zeta"))
    (repo / "src" / "draft.py").write_text(draft)
    status = git(repo, "status", "--porcelain", "--ignored")

    result = audit.measure_all(str(repo), audit.practice_settings.load_settings(str(repo), None))
    assert result["hotspots"][0]["name"] == "build_report"
    assert {f["file"] for f in result["findings"]} <= {"src/report.py", "src/tools.py", "src/main.py", "src/draft.py"}
    assert ("src/draft.py", "delta") in {(f["file"], f["name"]) for f in result["findings"]}
    assert not [f for f in result["findings"]
                if f["kind"] in ("growth", "orphan", "candidate") or f["metric"] == "outside_import"]
    assert result["not_measured"] == []

    ranked = audit.hotspots([finding("low", "b.py", "f"), finding("low", "b.py", "f"), finding("medium", "a.py", "g"),
                             finding("high", "c.py", ""), finding("medium", "a.py", "")])
    assert [(s["file"], s["name"], s["score"]) for s in ranked] == [
        ("c.py", "", 9), ("a.py", "", 3), ("a.py", "g", 3), ("b.py", "f", 2)]

    out = tmp_path / "report.md"
    full = run(repo, "--out", str(out))
    assert full.returncode == 0, full.stderr
    assert out.read_text() == full.stdout
    text = full.stdout
    assert text.index("## Hotspots") < text.index("## Findings") < text.index("## Not measured")
    hotspots = text[text.index("## Hotspots"):text.index("## Findings")]
    assert hotspots.split("\n")[2].startswith("1. `src/report.py:4` build_report score ")
    assert "high limit line 4 build_report: statements 60/25" in hotspots

    three = run(repo, "--hotspots", "3").stdout
    listed = three[three.index("## Hotspots"):three.index("## Findings")]
    assert [line[:3] for line in listed.split("\n") if line[:1].isdigit()] == ["1. ", "2. ", "3. "]
    assert three[three.index("## Findings"):] == text[text.index("## Findings"):]
    assert all(f"line {f['line']}" in three for f in result["findings"])

    inside = run(repo, "--out", str(repo / "report.md"))
    assert inside.returncode == 2
    assert not (repo / "report.md").exists()
    assert git(repo, "status", "--porcelain", "--ignored") == status
