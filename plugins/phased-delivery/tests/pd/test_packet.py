"""The stage packet, the context pack and --relocate of plan-check, in this process on the example plan of
test_pd_plan_check committed to a temporary repository."""

import contextlib
import copy
import io
import json
import subprocess
from unittest import mock

import pytest
from test_pd_plan_check import (
    FILES,
    P1,
    PHASE,
    brief,
    changed,
    cite,
    commit_base,
    docs,
    kinds,
    main,
    phased,
    sixth_listed,
    run,
)

from pd.cli import build_check
from pd.services import pack as pack_service
from pd.services.pack import PACK_CAP, pack
from pd.services.packet import packet, relocate

LIMIT = "LIMIT = 5\n\n\ndef check_rate(addr):\n    return counts[addr] < LIMIT\n"


def planned(root, files=FILES, texts=None, valid=True):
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


def cites(*items):
    return lambda f: brief(f, "01.2")["context"]["code_read"].extend(items)


def packed(root, base, sids=("01.2",), cap=None, **options):
    """pack's text, under cap when given in place of PACK_CAP."""
    with mock.patch.object(pack_service, "PACK_CAP", cap or pack_service.PACK_CAP):
        return pack(str(root / "plan"), list(sids), str(root), base, **options)


def stage_json(root, sid):
    return json.loads((root / "plan" / P1 / f"{sid}.json").read_text())


# --- the packet -----------------------------------------------------------------------------------------------------

def test_packet_carries_plan_text(tmp_path):
    files = changed(phased({"01": [], "02": ["01"]}, {"02.1": docs("02.1")}), sixth_listed)
    files["plan.json"]["decisions"].append({"id": "D2", "text": "Docs come last.", "reason": "they describe code",
                                            "phases": ["02"]})
    files[P1 + "phase.json"] = {**PHASE, "brief": {**PHASE["brief"], "notes": ["Keep counts per address."],
                                                   "assumptions": [{"status": "verified", "text": "one process",
                                                                    "evidence": "app/main.py"}]}}
    files["02-p/phase.json"] = {**PHASE, "brief": {**PHASE["brief"], "notes": ["Docs note."]}}
    files["plan.json"]["outcomes"].append({**files["plan.json"]["outcomes"][0], "id": "O2", "observable": "o2"})
    run(tmp_path, files)  # O2 has no test yet
    one, two = packet_of(tmp_path, "01.2"), packet_of(tmp_path, "02.1")
    for text in (one, two):
        assert "Decisions:\n- D1: Counts live in memory. Reason: single process\n" \
               "- D2: Docs come last. Reason: they describe code\n" in text
    assert "Assumptions:\n- Verified: one process (app/main.py)\n" in one
    assert "Notes:\n- Keep counts per address.\n" in one and "Docs note." not in one
    # a work stage sees the outcomes it tests, a docs stage every outcome
    assert "Outcomes:\n- O1 the sixth failed login answers 429 Check: test client posts /login six times\n" in one
    assert one.count("- O1 ") == 1 and "- O2 " not in one
    assert "writes `tests/test_limit.py::test_sixth` (outcome): the sixth failed login answers 429" \
           "; the test proves: p\n" in one
    assert "Assumptions:\nnone\n" in two and "Notes:\n- Docs note.\n" in two and "Keep counts" not in two
    assert "\nOutcomes:\n- O1 " in two and "\n- O2 o2 Check: " in two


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


def test_packet_names_kind_and_check_times(tmp_path):
    def change(f):
        kinds("skeleton+interfaces", "integration")(f)
        brief(f, "01.1")["checks"] = ["true"]
        brief(f, "01.2")["checks"] = ["true", "false"]
    planned(tmp_path, changed(change))
    assert "skeleton+interfaces" in packet_of(tmp_path, "01.1")
    phase = str(tmp_path / "plan" / P1)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        for args in (["start", phase], ["record", phase, "01.1", "--tool", "claude-code", "--model", "opus",
                                        "--effort", "high", "--exit", "0", "--tokens", "1", "--cost", "0"]):
            assert build_check.main(args + ["--repo", str(tmp_path)]) == 0, args
    recorded = stage_json(tmp_path, "01.1")["record"]["attempts"][-1]["checks"]
    text = packet_of(tmp_path, "01.2")
    assert "integration" in text
    assert f"\nCheck times:\n- true: {recorded[0]['seconds']} s\n- false: not yet run\n" in text


def test_packet_and_pack_usage(tmp_path):
    _, base = planned(tmp_path)
    plan = tmp_path / "plan"
    assert main([plan, "--repo", tmp_path, "--packet", "01.2"])[:2] == (0, packet(str(plan), "01.2", str(tmp_path)))
    code, _, err = main([plan, "--packet", "09.9"])
    assert code == 2 and "--packet 09.9 is not a stage of the plan" in err
    assert main([plan, "--repo", tmp_path, "--pack", "01.2"])[0] == 2
    code, out, _ = main([plan, "--repo", tmp_path, "--pack", "01.2", "--base", base])
    assert (code, out) == (0, packed(tmp_path, base))
    code, _, err = main([plan, "--repo", tmp_path, "--pack", "01.2", "--base", "nosuchcommit"])
    assert code == 2 and "nosuchcommit" in err


# --- the context pack -----------------------------------------------------------------------------------------------

def test_pack_finds_moved_citations(tmp_path):
    files = changed(cites(cite("app/limit.py:3-5", "def check_rate"), cite("app/limit.py:1", "LIMIT = 5"),
                          cite("app/views.py:1-2", "def login")))
    _, base = planned(tmp_path, files, {"app/limit.py": LIMIT, "app/views.py": "def login():\n    return check_rate()\n"})
    # an earlier stage moved check_rate down and dropped LIMIT, and moved login down inside its cited window
    (tmp_path / "app" / "limit.py").write_text("import os\nimport sys\nimport time\n\n\nWINDOW = 60\n\n\n"
                                               "def other():\n    pass\n\n\ndef check_rate(addr):\n"
                                               "    return counts[addr] < 5\n")
    (tmp_path / "app" / "views.py").write_text("import os\ndef login():\n    return check_rate()\n\n\n\n\nEND = 1\n")
    text = packed(tmp_path, base)
    assert "Not found:\nnone\n" in text
    # LIMIT is gone from the work tree, so the base's line shows
    assert f"### app/limit.py:1-4 as of {base} (changed by this phase)\n1: LIMIT = 5\n" in text
    assert "### app/limit.py:9-14\n9: def other():\n" in text
    assert "13: def check_rate(addr):\n14:     return counts[addr] < 5\n" in text
    assert "### app/views.py:1-6\n1: import os\n2: def login():\n" in text
    changes = text.split(f"Changes since {base}:\n")[1]
    assert changes.startswith("diff --git a/app/limit.py") and "+def other():\n" in changes


def test_pack_follows_citations_to_a_sibling(tmp_path):
    files = changed(cites(cite("app/limit.py:4-5", "def check_rate"), cite("app/limit.py:1", "LIMIT = 5")))
    _, base = planned(tmp_path, files, {"app/limit.py": LIMIT})
    # an earlier stage moved check_rate to a sibling file and rewrote LIMIT
    (tmp_path / "app" / "limit.py").write_text("LIMIT = 10\n")
    (tmp_path / "app" / "rate.py").write_text("from app.limit import LIMIT\n\n\ndef check_rate(addr):\n"
                                              "    return counts[addr] < LIMIT\n")
    text = packed(tmp_path, base)
    assert "Not found:\nnone\n" in text and "### app/rate.py:1-5\n1: from app.limit import LIMIT\n" in text
    assert f"### app/limit.py:1-4 as of {base} (changed by this phase)\n1: LIMIT = 5\n" in text
    assert "### app/limit.py:1-1\n" not in text


def test_pack_widens_to_unit(tmp_path):
    body = "".join(f"    x{i} = {i}\n" for i in range(18))
    lines = "".join(f"line {i}\n" for i in range(7, 16))
    files = changed(cites(cite("app/long.py:14", "x9 = 9"), cite("app/guide.md:11", "line 11")))
    _, base = planned(tmp_path, files, {
        "app/long.py": f"import os\n\n\ndef long():\n{body}    return x0\n\n\nEND = 1\n",
        "app/guide.md": f"# Guide\n\n## One\n```sh\n# not a heading\n```\n{lines}### Sub\n\nsub\n\n## Two\n\nother\n"})
    text = packed(tmp_path, base)
    # long() runs from its def on line 4 to its return on line 23
    assert "### app/long.py:4-23\n4: def long():\n" in text
    # One's section holds its ### Sub and ends the line before ## Two; the fenced '#' line is no heading
    assert "23:     return x0\n### app/guide.md:3-19\n3: ## One\n" in text
    assert "18: sub\n19: \n\nChanges since" in text


def test_pack_diff_since_base(tmp_path):
    files = changed(cites(cite("app/limit.py:1-2", "def check_rate")))
    git, base = planned(tmp_path, files, {"app/limit.py": "def check_rate(addr):\n    return True\n",
                                            "app/other.py": "X = 1\n"})
    assert f"Changes since {base}:\nnone\n" in packed(tmp_path, base)
    # the stage's file changes in a commit, the cited file in the work tree, an unrelated file in both
    (tmp_path / "app" / "views.py").write_text("def login():\n    return check_rate() and render()\n")
    (tmp_path / "app" / "other.py").write_text("X = 2\n")
    subprocess.run(git + ["commit", "-qam", "later"], check=True)
    (tmp_path / "app" / "limit.py").write_text("def check_rate(addr):\n    return False\n")
    (tmp_path / "app" / "other.py").write_text("X = 3\n")
    changes = packed(tmp_path, base).split(f"Changes since {base}:\n")[1].split("\nLeft out")[0]
    assert "+    return check_rate() and render()\n" in changes and "+    return False\n" in changes
    assert "other.py" not in changes
    with pytest.raises(ValueError, match="nosuchcommit"):
        packed(tmp_path, "nosuchcommit")


def test_pack_function_context(tmp_path):
    body = "".join(f"    x{i} = {i}\n" for i in range(10))
    _, base = planned(tmp_path, texts={"app/views.py": f"def login():\n{body}    return render()\n"})
    (tmp_path / "app" / "views.py").write_text(f"def login():\n{body.replace('x8 = 8', 'x8 = 80')}    return render()\n")
    plain, whole = packed(tmp_path, base), packed(tmp_path, base, review=())
    assert "+    x8 = 80\n" in plain and "\n def login():\n" not in plain
    assert "\n def login():\n     x0 = 0\n" in whole and "+    x8 = 80\n" in whole
    # a review leaves out the sections its guide does not use, headings and all
    lean = packed(tmp_path, base, review=("helpers", "headroom"))
    assert "Helpers:" in whole and "Headroom:" in whole and "Helpers:" not in lean and "Headroom:" not in lean
    assert "Definitions:" in lean and "Excerpts:" in lean
    tiny = packed(tmp_path, base, cap=50, review=())
    assert f"over the cap; run: git diff --function-context {base} -- " in tiny and "diff --git" not in tiny


def test_pack_over_cap_lists_left_out(tmp_path):
    files = changed(cites(cite("app/big.py:1-40", "def f0", "big"), cite("app/small.py:1", "S = 1", "small")))
    _, base = planned(tmp_path, files, {"app/big.py": "".join(f"def f{i}():\n    return {i}\n" for i in range(20)),
                                          "app/small.py": "S = 1\n"})
    (tmp_path / "app" / "views.py").write_text("def login():\n    return 1\n")
    full = packed(tmp_path, base)
    assert "Left out (over the cap):\nnone\n" in full and PACK_CAP == 80000
    # Definitions are left out first, then the largest excerpt
    cut = packed(tmp_path, base, cap=len(full) - 1)
    assert len(cut) < len(full) and "\nDefinitions:\nomitted (over the cap)\n" in cut
    assert "### app/big.py" in cut and "Left out (over the cap):\nnone\n" in cut
    cut = packed(tmp_path, base, cap=len(cut) - 1)
    assert "### app/big.py" not in cut and "### app/small.py:1-1\n1: S = 1\n" in cut
    assert "Left out (over the cap):\n- `app/big.py:1-40`\n" in cut and "+    return 1\n" in cut
    tiny = packed(tmp_path, base, cap=50)
    assert f"over the cap; run: git diff {base} -- " in tiny and "diff --git" not in tiny
    assert "- `app/big.py:1-40`\n- `app/small.py:1`\n" in tiny


def test_pack_holds_quoted_sections(tmp_path):
    def change(f):
        f["plan.json"]["docs"] = {"design": "design.md"}
        brief(f, "01.2")["context"]["design"].extend([
            {"doc": "design", "section": "Measurer", "quote": "Counts each function"},
            {"doc": "design", "section": "Measurer", "quote": "Nested lines stay"},
            {"doc": "design", "section": "Nowhere", "quote": "Not this one"}])
        brief(f, "01.2")["context"]["code_read"].append(cite("app/views.py:1", "def login"))
    _, base = planned(tmp_path, changed(change), {
        "design.md": "# Design\n\n## Measurer\n\nCounts each function.\n\n### Detail\n\nNested lines stay.\n\n"
                     "## Other\n\nNot this one.\n"})
    measurer = "### design: Measurer\nCounts each function.\n\n### Detail\n\nNested lines stay.\n"
    full = packed(tmp_path, base)
    assert f"\nDesign text:\n{measurer}\nExcerpts:\n" in full and full.count("### design: Measurer") == 1
    assert "Not found:\n- design: Nowhere\n" in full and "Not this one" not in full
    # over the cap Definitions go first, then the code excerpt, while the quoted design section stays
    cut = packed(tmp_path, base, cap=len(full) - 1)
    assert "\nDefinitions:\nomitted (over the cap)\n" in cut and "### app/views.py" in cut
    cut = packed(tmp_path, base, cap=len(cut) - 1)
    assert f"\nDesign text:\n{measurer}" in cut and "### app/views.py" not in cut
    assert "Left out (over the cap):\n- `app/views.py:1`\n" in cut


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


def test_pack_shows_helpers_definitions_and_headroom(tmp_path):
    body = "".join(f"    x{i} = {i}\n" for i in range(23))
    _, base = planned(tmp_path, texts={
        "app/views.py": f"import lib.util\n\n\ndef login(a, b=1):\n{body}    return a\n",
        "app/models.py": "class User(Base):\n    pass\n\n\ndef find(name: str) -> User:\n    pass\n",
        "lib/util.py": "def shared(x, *rest):\n    return x\n",
        ".phased-delivery/helpers.json": json.dumps({"helpers": [
            {"name": "finder", "rules": "look users up with find", "forbid": [],
             "interface": {"where": "app/models.py:5", "shows": "def find"}},
            {"name": "logger", "rules": "log through lib.log", "forbid": []}]})})
    text = packed(tmp_path, base)
    assert "\nHelpers:\n- finder: look users up with find\n  app/models.py:2:     pass\n" in text
    assert "  app/models.py:5: def find(name: str) -> User:\n  app/models.py:6:     pass\n" in text
    assert "\n- logger: log through lib.log\n\nDefinitions:\n" in text
    assert ("\nDefinitions:\n- app/models.py:1: class User(Base)\n- app/models.py:5: def find(name: str) -> User\n"
            "- app/views.py:4: def login(a, b=1)\n- lib/util.py:1: def shared(x, *rest)\n\nHeadroom:\n"
            "- app/views.py: file_lines 28/500\n"
            "- app/views.py:4 login: statements 24/25, nesting 0/3, branches 0/10, params 2/5, returns 1/4\n\nDesign text:\n") in text
    small = packed(tmp_path, base, cap=len(text) - 1)
    assert "\nDefinitions:\nomitted (over the cap)\n" in small and "- finder: look users up with find\n" in small
    (tmp_path / ".phased-delivery" / "helpers.json").unlink()
    assert "\nHelpers:\nnone\n" in packed(tmp_path, base)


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


def test_pack_relative_repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    _, base = planned(root, changed(cites(cite("app/views.py:1-2", "def login"))))
    whole = pack(str(root / "plan"), ["01.2"], str(root), base)
    monkeypatch.chdir(tmp_path)
    # Git runs `git -C top` with cwd top, so a relative top other than "." would be applied twice
    assert pack(str(root / "plan"), ["01.2"], "repo", base) == whole


# --- relocate -------------------------------------------------------------------------------------------------------

def test_relocate_rewrites_moved_citations(tmp_path):
    moved = [cite("app/limit.py:4-5", "def check_rate"), cite("app/limit.py:1", "LIMIT = 5"),
             cite("app/limit.py:2", "COUNT = 0"), cite("app/views.py:1", "def login")]

    def change(f):
        brief(f, "01.2")["context"]["code_read"] = moved
        brief(f, "01.1")["context"]["code_read"] = [cite("app/limit.py:1", "LIMIT = 5")]
        f[P1 + "01.1.json"]["record"] = {"attempts": [{"n": 1}]}  # tried: its citations stay as they are
    _, base = planned(tmp_path, changed(change), {"app/limit.py": LIMIT.replace("\n\n\n", "\nCOUNT = 0\n\n")},
                      valid=False)
    before = {sid: stage_json(tmp_path, sid) for sid in ("01.1", "01.2")}
    # an earlier stage moved check_rate to a sibling file, LIMIT down and dropped COUNT
    (tmp_path / "app" / "limit.py").write_text("import os\n\n\n\n\nLIMIT = 5\n")
    (tmp_path / "app" / "rate.py").write_text("from app.limit import LIMIT\n\n\ndef check_rate(addr):\n"
                                              "    return counts[addr] < LIMIT\n")
    code, out, _ = main([tmp_path / "plan", "--repo", tmp_path, "--relocate", "01", "--base", base])
    assert (code, out.splitlines()) == (0, ["01.2: app/limit.py:4-5 -> app/rate.py:1-5",
                                            "01.2: app/limit.py:1 -> app/limit.py:3-6"])
    expected = copy.deepcopy(before["01.2"])
    expected["brief"]["context"]["code_read"][0]["where"] = "app/rate.py:1-5"
    expected["brief"]["context"]["code_read"][1]["where"] = "app/limit.py:3-6"
    assert {sid: stage_json(tmp_path, sid) for sid in ("01.1", "01.2")} == {"01.1": before["01.1"], "01.2": expected}


@pytest.mark.parametrize("where, record", [("app/limit.py", {}), ("app/limit.py:1", {"revisions": {"1": "pinned"}})],
                         ids=["malformed where", "pinned stage"])
def test_relocate_leaves_stage(tmp_path, where, record):
    def change(f):
        brief(f, "01.2")["context"]["code_read"] = [cite(where, "LIMIT = 5")]
        f[P1 + "01.2.json"]["record"] = record
    _, base = planned(tmp_path, changed(change), {"app/limit.py": "LIMIT = 5\n"}, valid=False)
    before = (tmp_path / "plan" / P1 / "01.2.json").read_text()
    (tmp_path / "app" / "limit.py").write_text("import os\n\n\n\n\nLIMIT = 5\n")
    assert relocate(str(tmp_path / "plan"), "01", str(tmp_path), base) == (0, [], [])
    assert (tmp_path / "plan" / P1 / "01.2.json").read_text() == before


def test_pack_of_outline_stages(tmp_path):
    # a phase reviser at prepare packs stages that hold outlines only: their load citations stand for code_read
    from test_layered_plan import layered, outlined
    _, base = planned(tmp_path, changed(layered, outlined), {"app/views.py": "def login():\n    return 1\n"})
    text = packed(tmp_path, base, sids=("01.1", "01.2"))
    assert "Not found:\nnone\n" in text and "### app/views.py:1-2\n1: def login():\n" in text
