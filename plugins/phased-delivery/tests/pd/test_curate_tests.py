"""curate-tests.py run on a repository, with a fake claude as the judge."""

import json
import os
from pathlib import Path
import subprocess
import sys

from conftest import fake_env

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "curate-tests.py"
OFFER = {"tool": "claude-code", "subagent_model_choice": "allowed",
         "models": [{"id": m, "efforts": ["medium", "high"]} for m in ("sonnet", "opus")]}


def entry(test, verdict="remove", **fields):
    return {"test": test, "verdict": verdict, "failed": [1] if verdict == "remove" else [], "decides": None,
            "silent": None, "harm": None, "covered_by": None, "weak": [], "reason": "r", "first": None,
            "last": None, **fields}


def judged(**files):
    return {"structured": {"files": [{"path": path, "tests": tests} for path, tests in files.items()]}}


def curate(repo, texts, steps):
    """The report of one run over a repository holding texts, committed."""
    top = Path(repo.top)
    for path, text in texts.items():
        (top / path).parent.mkdir(exist_ok=True)
        (top / path).write_text(text)
    repo.output("add", ".")
    repo.output("commit", "-q", "-m", "base")
    offer, records = top.parent / "offer.json", top.parent / "records"
    offer.write_text(json.dumps(OFFER))
    records.mkdir()
    env = {**os.environ, **fake_env(top, steps), "AI_CODEX": "off", "TMPDIR": str(records)}
    return subprocess.run([sys.executable, str(SCRIPT), "--repo", str(top), "--available", str(offer)], env=env,
                          capture_output=True, text=True, check=True).stdout


def listed(report):
    """The names the report lists under each of its sections."""
    sections = {}
    for line in report.splitlines():
        if line.startswith("## "):
            names = sections.setdefault(line[3:], [])
        elif line.startswith("- `"):
            names.append(line.split("`")[1])
    return sections


def test_run_deletes_failing_tests_of_every_language_and_lists_what_it_left(repo):
    go_keep = "package notes\n\nfunc TestSaveKeeps(t *testing.T) {\n\tcheck(t, save())\n}\n"
    go_drop = "\nfunc TestBanner(t *testing.T) {\n\tcheck(t, banner())\n}\n"
    sh_drop = 'test_banner() {\n  grep -q Notes README.md\n}\n'
    sh_keep = '\ntest_save_keeps() {\n  save one && save two && grep -q one notes\n}\n'
    py_drop = '\n\ndef test_banner():\n    assert "Notes" in banner()\n'
    py_keep = '\n\ndef test_save_keeps():\n    assert save("two") == ["one", "two"]\n    assert save("three")\n'
    steps = [judged(**{
        "notes_test.go": [entry("notes_test.go::TestSaveKeeps", "keep"), entry("notes_test.go::TestBanner")],
        "tests/notes.sh": [entry("tests/notes.sh::test_banner", first=1, last=3),
                           entry("tests/notes.sh::test_save_keeps", first=4, last=7)],
        "tests/test_notes.py": [entry("tests/test_notes.py::test_banner"),
                                entry("tests/test_notes.py::test_save_keeps", "keep", weak=["second"])]})]

    report = curate(repo, {"notes_test.go": go_keep + go_drop, "tests/notes.sh": sh_drop + sh_keep,
                           "tests/test_extra.py": "def test_extra():\n    assert extra()\n",
                           "tests/test_notes.py": "import notes" + py_drop + py_keep}, steps)

    top = Path(repo.top)
    assert (top / "notes_test.go").read_text() == go_keep
    assert (top / "tests/test_notes.py").read_text() == "import notes\n" + py_keep
    assert (top / "tests/notes.sh").read_text() == sh_keep
    sections = listed(report)
    assert sections["Removed"] == ["notes_test.go::TestBanner", "tests/notes.sh::test_banner",
                                   "tests/test_notes.py::test_banner"]
    assert sections["Removals refused"] == ["tests/notes.sh::test_save_keeps"]
    assert sections["Not judged"] == ["tests/test_extra.py"]


def test_duplicate_is_deleted_only_while_its_cover_in_another_batch_stays(repo):
    padding = "# padding\n" * 2500  # two such files are more than one batch holds
    twin_of_kept = "\n\ndef test_twin_of_kept():\n    assert one()\n"
    twin_of_dropped = "\n\ndef test_twin_of_dropped():\n    assert two()\n"
    kept = "\n\ndef test_kept():\n    assert one()\n"
    dropped = "\n\ndef test_dropped():\n    assert two()\n"
    steps = [judged(**{"tests/test_a.py": [
                 entry("tests/test_a.py::test_twin_of_kept", failed=[6], covered_by="tests/test_b.py::test_kept"),
                 entry("tests/test_a.py::test_twin_of_dropped", failed=[6],
                       covered_by="tests/test_b.py::test_dropped")]}),
             judged(**{"tests/test_b.py": [entry("tests/test_b.py::test_kept", "keep"),
                                           entry("tests/test_b.py::test_dropped")]})]

    curate(repo, {"tests/test_a.py": padding + twin_of_kept + twin_of_dropped,
                  "tests/test_b.py": padding + kept + dropped}, steps)

    top = Path(repo.top)
    assert (top / "tests/test_b.py").read_text() == padding + kept
    assert (top / "tests/test_a.py").read_text() == padding + twin_of_dropped
