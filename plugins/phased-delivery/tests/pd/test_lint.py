"""The practice settings' linters at the stage gate: pd.measure on a change to a committed temporary repository, with
a fake linter first on PATH."""

import json
import os
import subprocess

import pytest

from pd import measure
from pd.data import settings
from pd.measure import lint as lint_module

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


def staged(root, paths):
    brief = {"kind": "internals", "files": [{"path": p} for p in paths], "uses": [], "provides": [], "allow": []}
    return measure.measure_stage(str(root), "HEAD", str(root / "docs/plan"), [], brief, [])


def lint(result):
    return [f for f in result["findings"] if f["kind"] == "lint"]


def test_lint_finding_fails_gate(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    committed(root, {"tools/run.sh": "#!/bin/sh\n"}, [SHELLCHECK], {"fail_level": "medium"})
    write(root, {"tools/run.sh": "#!/bin/sh\necho $1\n"})
    fake_shellcheck(tmp_path, monkeypatch, f"tools/run.sh:2:1: {SC2086}\n")
    found = lint(measured(root, ["tools/run.sh"]))
    keys = ("kind", "file", "line", "name", "metric", "value", "limit", "level", "edited")
    assert [{k: f[k] for k in keys} for f in found] == [
        {"kind": "lint", "file": "tools/run.sh", "line": 2, "name": "", "metric": "shellcheck", "value": 1,
         "limit": 0, "level": "medium", "edited": True}]
    assert "[SC2086]" in found[0]["detail"]
    gated = staged(root, ["tools/run.sh"])
    assert [f["level"] for f in lint(gated)] == ["high"]
    assert measure.is_high(gated)


def test_unchanged_lines_give_no_finding(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    committed(root, {"tools/run.sh": "echo $1\ntrue\n"}, [SHELLCHECK], {})
    write(root, {"tools/run.sh": "echo $1\ntrue\necho $2\n"})
    fake_shellcheck(tmp_path, monkeypatch, f"tools/run.sh:1:6: {SC2086}\ntools/run.sh:3:6: {SC2086}\n")
    assert [f["line"] for f in lint(measured(root, ["tools/run.sh"]))] == [3]


def test_missing_linter_leaves_file_not_measured(tmp_path):
    root = tmp_path / "repo"
    committed(root, {"tools/run.sh": "#!/bin/sh\n"}, [{"files": "*.sh", "command": ["no-such-linter-pd"]}],
              {"fail_level": "medium"})
    write(root, {"tools/run.sh": "#!/bin/sh\necho $1\n"})
    result = measured(root, ["tools/run.sh"])
    assert [p for p in result["not_measured"] if p.startswith("tools/run.sh: ")] != []
    assert "tools/run.sh" not in result["not_measured"]
    assert lint(result) == []
    assert not measure.is_high(staged(root, ["tools/run.sh"]))


def test_invalid_linters_entries_rejected(tmp_path):
    plan = tmp_path / "plan"
    plan.mkdir()
    for entry in ({"files": "*.sh"}, {"files": "*.sh", "command": "shellcheck"},
                  {**SHELLCHECK, "level": "severe"}, {"files": "*.sh", "command": []}):
        (plan / "build.json").write_text(json.dumps({"linters": [entry]}))
        with pytest.raises(ValueError, match=r"build\.json: linters"):
            settings.load_settings(str(tmp_path), str(plan))


def test_same_files_in_one_file_both_kept(tmp_path):
    root = tmp_path / "repo"
    committed(root, {}, [{"files": "*.sh", "command": ["shellcheck"]}, {"files": "*.sh", "command": ["shfmt", "-d"]}],
              {"linters": [{"files": "*.py", "command": ["x"]}]})
    found = settings.load_settings(str(root), str(root / "docs/plan"))["linters"]
    assert [x["command"] for x in found] == [["shellcheck"], ["shfmt", "-d"], ["x"]]


def test_build_linter_replaces_registry_entry_with_same_files(tmp_path):
    root = tmp_path / "repo"
    committed(root, {}, [{"files": "*.sh", "command": ["shellcheck"]}], {"linters": [{**SHELLCHECK, "level": "low"}]})
    assert settings.load_settings(str(root), str(root / "docs/plan"))["linters"] == [{**SHELLCHECK, "level": "low"}]


def test_dash_path_never_passed(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    committed(root, {"tools/run.sh": "#!/bin/sh\n"}, [SHELLCHECK], {})
    write(root, {"tools/run.sh": "#!/bin/sh\necho $1\n", "-x.sh": "echo $1\n"})
    args = fake_shellcheck(tmp_path, monkeypatch, f"tools/run.sh:2:6: {SC2086}\n")
    result = measured(root, ["tools/run.sh", "-x.sh"])
    assert [p for p in result["not_measured"] if p.startswith("-x.sh: ")] != []
    assert "-x.sh" not in result["not_measured"]
    passed = args.read_text().splitlines()
    assert "tools/run.sh" in passed and "-x.sh" not in passed
    assert [(f["file"], f["line"]) for f in lint(result)] == [("tools/run.sh", 2)]


def test_linter_timeout_leaves_file_not_measured(monkeypatch):
    calls = []

    def hang(args, **kwargs):
        calls.append(kwargs)
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(lint_module.subprocess, "run", hang)
    result = lint_module.lint_findings("/nowhere", ["tools/run.sh"], [{**SHELLCHECK, "level": "medium"}],
                                       lambda p: None)
    assert [r.split(": ")[0] for r in result["reasons"]] == ["tools/run.sh"]
    assert result["findings"] == [] and result["covered"] == []
    assert [c["timeout"] for c in calls] == [120]
