import subprocess
import sys

from test_run_phase import (BUILD_ONE, BUILD_TWO, FAILED_TWO, PLAN, PLAN_DIR, REVIEW, REVISED_NOTHING, SCRIPTS,
                            STAGES, drive, make_repo, raise_two, read)


def assess(repo):
    result = subprocess.run([sys.executable, SCRIPTS / "assess-run.py", repo / PLAN_DIR, "--repo", repo],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout


def sections(text):
    """{title: body} of the fact sheet's ## sections, in order."""
    parts = text.split("\n## ")[1:]
    return {p.split("\n", 1)[0]: p.split("\n", 1)[1].strip() for p in parts}


TITLES = ["Plan", "Time", "Tokens by role", "Failures", "Halts", "Revisions", "Review findings", "Process feedback",
          "Planning sessions", "Work by model"]


def test_fact_sheet_of_built_phase(tmp_path):
    repo = make_repo(tmp_path, PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})
    assert drive(repo, [REVISED_NOTHING, {**BUILD_ONE, "exit": 3}]).returncode == 10
    one = {**BUILD_ONE, "report": "Wrote one.\nProcess: the packet missed the test helper\nResult: done"}
    result = drive(repo, [one, FAILED_TWO, raise_two(2), BUILD_TWO, REVIEW])
    assert result.returncode == 0, result.stdout + result.stderr
    assert read(repo, "phase.json")["record"]["built"]
    text = assess(repo)
    assert text.startswith("# Assessment facts: Demo\n")
    found = sections(text)
    assert list(found) == TITLES
    assert "- Phases built: 1 of 1" in found["Plan"] and "- Stages committed: 2 of 2" in found["Plan"]
    assert "Attempts by result: accepted 2, error 1, failed 1" in found["Failures"]
    [halt] = found["Halts"].splitlines()
    assert halt.startswith("- 01 build 01.1: build-error, wait ") and ", wait open" not in halt
    assert "- 01.2 built at revision 2: latest revision accepted" in found["Revisions"]
    assert "- 01 revise (gpt-9-sol high): revised" in found["Revisions"]
    assert found["Process feedback"] == "- 01.1 build (gpt-9-sol high): the packet missed the test helper"
    assert "| build | 4 |" in found["Tokens by role"] and "| review | 1 |" in found["Tokens by role"]
    assert found["Work by model"].startswith("Range `") and "2 accepted stages" in found["Work by model"]


def test_fact_sheet_of_unbuilt_plan(tmp_path):
    repo = make_repo(tmp_path, PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})
    found = sections(assess(repo))
    assert list(found) == TITLES
    assert "- 01 Demo: not built" in found["Plan"]
    assert all(found[t] == "None." for t in TITLES if t not in ("Plan", "Planning sessions"))
