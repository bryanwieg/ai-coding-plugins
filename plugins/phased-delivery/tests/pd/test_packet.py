import copy
import json
import subprocess

import pytest
from test_pd_plan_check import (
    P1,
    PHASE,
    brief,
    changed,
    cite,
    commit_base,
    docs,
    main,
    phased,
    sixth_listed,
    run,
)

from pd.effects.system import Git, Runner
from pd.rules import citations
from pd.services import sources
from pd.services.pack import pack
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


def packed(root, base, sids=("01.2",), **options):
    return pack(str(root / "plan"), list(sids), str(root), base, **options)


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


def test_pack_holds_test_helpers(tmp_path):
    long = "def long():\n" + "".join(f"    x{i} = {i}\n" for i in range(150))
    files = changed(lambda f: brief(f, "01.2")["files"].extend(
        {"path": f"tests/{name}", "action": "edit", "role": "r", "lines": "under 30"}
        for name in ("test_x.py", "test_bad.py")))
    _, base = planned(tmp_path, files, {
        "tests/test_x.py": "import pytest\n\n\n@pytest.fixture\ndef repo():\n    return 1\n\n\ndef make(x):\n"
                           f"    return x\n\n\ndef test_one(repo):\n    assert make(repo)\n\n\n{long}",
        "tests/test_bad.py": "def broken(:\n    pass\n"})
    excerpts = packed(tmp_path, base).split("\nExcerpts:\n")[1]
    assert excerpts.startswith("### tests/test_x.py:4-6\n4: @pytest.fixture\n5: def repo():\n6:     return 1\n"
                               "### tests/test_x.py:9-10\n9: def make(x):\n10:     return x\n\nChanges since")
    assert "test_one" not in excerpts and "def long" not in excerpts and "test_bad" not in excerpts


@pytest.mark.parametrize("padding", [7000, 5300], ids=["diff over the cap", "other sections over the cap"])
def test_review_pack_shows_whole_functions_only_when_all_of_it_fits(tmp_path, padding):
    source = "def login():\n" + "    # padding\n" * padding + "    return render()\n"
    _, base = planned(tmp_path, changed(), {"app/views.py": source}, valid=False)
    (tmp_path / "app/views.py").write_text(source.replace("render()", "updated()"))
    text = packed(tmp_path, base, ("01.1", "01.2"), review=())
    assert "+    return updated()" in text and len(text) <= 80000 and "omitted (over the cap)" not in text
    (tmp_path / "app/views.py").write_text(source.replace("padding", "changed"))
    assert f"over the cap; run: git diff {base} -- " in packed(tmp_path, base, ("01.1", "01.2"), review=())


def test_pack_headroom_over_limit(tmp_path):
    body = "".join(f"    x{i} = {i}\n" for i in range(39))
    pad = "".join(f"P{i} = {i}\n" for i in range(620 - 43))
    files = changed(lambda f: brief(f, "01.2")["files"].append(
        {"path": "app/legacy.py", "action": "edit", "role": "r", "lines": "under 30"}))
    calls = "".join(f"print({i})\n" for i in range(26))
    _, base = planned(tmp_path, files, {"app/legacy.py": f"{calls}def slow():\n{body}    return x0\n\n\n{pad}"})
    text = packed(tmp_path, base)
    assert "\nHeadroom:\n- app/legacy.py: file_lines 646/500\n" in text
    assert "- app/legacy.py:1 <module>: statements 26/25, nesting 0/3, branches 0/10\n" in text
    assert "- app/legacy.py:27 slow: statements 40/25, nesting 0/3, branches 0/10, params 0/5, returns 1/4\n" in text


def test_pack_plan_changes_for_docs_stage(tmp_path):
    files = changed(phased({"01": [], "02": ["01"]}, {"02.1": docs("02.1")}))
    _, base = planned(tmp_path, files)
    plan = tmp_path / "plan"
    (plan / P1 / "phase.json").write_text(json.dumps({**PHASE, "record": {"start_commit": base}}))
    (tmp_path / "app" / "views.py").write_text("changed\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "new.md").write_text("new\n")
    assert "\nPlan changes:\n- app/views.py\n- docs/new.md\n- plan/01-rate-limit/phase.json\n" \
        in packed(tmp_path, base, ("02.1",))
    assert "Plan changes:" not in packed(tmp_path, base)
    (plan / P1 / "phase.json").write_text(json.dumps({**PHASE, "record": {"start_commit": "0" * 40}}))
    with pytest.raises(ValueError, match=f"^git diff {'0' * 40}:"):
        packed(tmp_path, base, ("02.1",))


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


def test_relocated_reads_only_tracked_text_siblings(tmp_path, monkeypatch):
    # the cited words are gone from a.md; each sibling that holds them is one relocated must not read
    monkeypatch.setattr(sources, "TEXT_MAX", 100)
    words = "the moved words"
    for name, text in (("a.md", "# A\n"), ("big.md", words + "\n" + "x" * 100), ("bin.md", words + "\n\0")):
        (tmp_path / name).write_text(text)
    git, _ = commit_base(tmp_path)
    (tmp_path / "untracked.md").write_text(words + "\n")
    repo = Git(str(tmp_path), Runner())
    assert sources.relocated(repo, "HEAD", "a.md:1", words, []) is None
    # a path the stage lists is read though untracked, and so is a tracked sibling
    assert sources.relocated(repo, "HEAD", "a.md:1", words, ["untracked.md"])[0] == "untracked.md"
    subprocess.run([*git, "add", "untracked.md"], check=True)
    assert sources.relocated(repo, "HEAD", "a.md:1", words, [])[0] == "untracked.md"


def test_starts_normalizes_each_line_once(monkeypatch):
    # a file without the words costs one norm per line, whatever the width: every sibling of a moved citation is one
    calls = []
    norm = citations.norm
    monkeypatch.setattr(citations, "norm", lambda t: calls.append(t) or norm(t))
    lines = ["Some *text*", "", "`here` and", "there"] * 250
    assert citations.located("a.md", 1, 40, lines, list, "words that are gone") is None
    assert len(calls) == len(lines) + 1
    assert citations.located("a.md", 3, 3, lines[:4], list, "here and THERE")[:3] == ("a.md", 1, 4)


def test_pack_lists_the_stages_built_earlier(tmp_path):
    # 01.2's brief was written before 01.1 was built, so its pack names 01.1's commit and the files it changed
    _, base = planned(tmp_path, changed(sixth_listed), {"app/limit.py": LIMIT})
    assert "Built earlier in this phase:" not in packed(tmp_path, base)
    path = tmp_path / "plan" / P1 / "01.1.json"
    path.write_text(json.dumps({**stage_json(tmp_path, "01.1"), "record": {"commit": base}}))
    line = next(x for x in packed(tmp_path, base).split("\nBuilt earlier in this phase:\n")[1].splitlines())
    assert line.startswith(f"- 01.1 {stage_json(tmp_path, '01.1')['brief']['title']}: commit {base[:10]}, changed ")
    assert "app/limit.py" in line
    assert "Built earlier in this phase:" not in packed(tmp_path, base, ("01.1", "01.2"), review=())
