import copy
import json
import subprocess

from test_pd_plan_check import (
    P1,
    brief,
    changed,
    cite,
    commit_base,
    main,
    sixth_listed,
    run,
)

from pd.services.packet import packet

LIMIT = "LIMIT = 5\n\n\ndef check_rate(addr):\n    return counts[addr] < LIMIT\n"


def planned(root, files, texts=None, valid=True):
    """texts {path: text} and the plan, checked clean when valid, committed under root: (git prefix, base commit).
    --packet, --pack and --relocate read a plan without checking it, so a test of them may write an invalid one."""
    for path, text in (texts or {}).items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    code, rows, _ = run(root, files)
    assert code == 0 or not valid, rows
    return commit_base(root)


def packet_of(root, sid):
    text = packet(str(root / "plan"), sid)
    assert text is not None
    return text


def stage_json(root, sid):
    return json.loads((root / "plan" / P1 / f"{sid}.json").read_text())


def test_outcomes_sharing_a_test(tmp_path):
    # one parametrized test proving two outcomes: each line keeps its own outcome's text
    files = changed(sixth_listed)
    files["plan.json"]["outcomes"].append({**files["plan.json"]["outcomes"][0], "id": "O2", "observable": "o2"})
    tests = brief(files, "01.2")["tests"]
    tests.append({**tests[0], "proves": "q", "outcome": "O2"})
    run(tmp_path, files)
    one = packet_of(tmp_path, "01.2")
    assert "- O1 the sixth" in one and "\n- O2 o2 Check: " in one
    assert "(outcome): the sixth failed login answers 429; the test proves: p\n" in one
    assert "(outcome): o2; the test proves: q\n" in one
    phase_md = (tmp_path / "plan" / P1 / "phase.md").read_text()
    assert "| the sixth failed login answers 429 | `tests/test_limit.py::test_sixth` |" in phase_md
    assert "| o2 | `tests/test_limit.py::test_sixth` |" in phase_md


def test_relocate_rewrites_moved_citations(tmp_path):
    moved = [cite("app/limit.py:4-5", "def check_rate"), cite("app/limit.py:1", "LIMIT = 5"),
             cite("app/limit.py:2", "COUNT = 0"), cite("app/views.py:1", "def login")]

    def change(f):
        brief(f, "01.2")["context"]["code_read"] = moved
        brief(f, "01.1")["context"]["code_read"] = [cite("app/limit.py:1", "LIMIT = 5")]
        f[P1 + "01.1.json"]["record"] = {"attempts": [{"n": 1}]}  # tried: its citations stay as they are
    git, base = planned(tmp_path, changed(change), {"app/limit.py": LIMIT.replace("\n\n\n", "\nCOUNT = 0\n\n")},
                        valid=False)
    before = {sid: stage_json(tmp_path, sid) for sid in ("01.1", "01.2")}
    # an earlier stage moved check_rate to a sibling file, LIMIT down and dropped COUNT
    (tmp_path / "app" / "limit.py").write_text("import os\n\n\n\n\nLIMIT = 5\n")
    (tmp_path / "app" / "rate.py").write_text("from app.limit import LIMIT\n\n\ndef check_rate(addr):\n"
                                              "    return counts[addr] < LIMIT\n")
    subprocess.run([*git, "add", "app/rate.py"], check=True)  # the driver commits a stage; only tracked siblings count
    code, out, _ = main([tmp_path / "plan", "--repo", tmp_path, "--relocate", "01", "--base", base])
    assert (code, out.splitlines()) == (0, ["01.2: app/limit.py:4-5 -> app/rate.py:1-5",
                                            "01.2: app/limit.py:1 -> app/limit.py:3-6"])
    expected = copy.deepcopy(before["01.2"])
    expected["brief"]["context"]["code_read"][0]["where"] = "app/rate.py:1-5"
    expected["brief"]["context"]["code_read"][1]["where"] = "app/limit.py:3-6"
    assert {sid: stage_json(tmp_path, sid) for sid in ("01.1", "01.2")} == {"01.1": before["01.1"], "01.2": expected}
