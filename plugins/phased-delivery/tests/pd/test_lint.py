"""The practice settings' linters at the stage gate: pd.measure on a change to a committed temporary repository, with
a fake linter first on PATH."""

import json
import os
import subprocess


from pd import measure
from pd.data import settings

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
SHELLCHECK = {"files": "*.sh", "command": ["shellcheck", "-f", "gcc"]}
SCOPE = {"allow": [], "contract_paths": []}
SC2086 = "warning: Double quote to prevent globbing and word splitting. [SC2086]"


def write(root, texts):
    for path, text in texts.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)


def committed(root, base, linters, build):
    """A repository under root of one commit holding base, a registry of linters and docs/plan/build.json build."""
    write(root, {".phased-delivery/helpers.json": json.dumps({"linters": linters}), "docs/plan/plan.json": "{}",
                 "docs/plan/build.json": json.dumps(build), **base})
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "base"]):
        subprocess.run(["git", "-C", str(root), *args], env={**os.environ, **GIT_ENV}, capture_output=True, check=True)


def fake_shellcheck(tmp_path, monkeypatch, report):
    """A shellcheck first on PATH that writes its arguments, one per line, to a file outside the repository and
    prints report; that file."""
    bin_dir, args, out = tmp_path / "bin", tmp_path / "args", tmp_path / "report"
    bin_dir.mkdir()
    out.write_text(report)
    (bin_dir / "shellcheck").write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{args}'\ncat '{out}'\n")
    (bin_dir / "shellcheck").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return args


def measured(root, paths):
    return measure.measure(str(root), "HEAD", paths, settings.load_settings(str(root), str(root / "docs/plan")), SCOPE)


def lint(result):
    return [f for f in result["findings"] if f["kind"] == "lint"]


def test_unchanged_lines_give_no_finding(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    base = {"tools/run.sh": "echo $1\ntrue\n", "app.py": "A = 1\n", "main.go": "package main\n"}
    committed(root, base, [{**SHELLCHECK, "files": "*"}], {})
    write(root, {"tools/run.sh": "echo $1\ntrue\necho $2\n", "app.py": "A = 1\nB = 2\n",
                 "main.go": "package main\nvar B = 2\n"})
    added = {"tools/run.sh": 3, "app.py": 2, "main.go": 2}
    report = "".join(f"{path}:1:1: {SC2086}\n{path}:{line}:1: {SC2086}\n" for path, line in added.items())
    fake_shellcheck(tmp_path, monkeypatch, report)
    assert [(f["file"], f["line"]) for f in lint(measured(root, list(added)))] == list(added.items())
