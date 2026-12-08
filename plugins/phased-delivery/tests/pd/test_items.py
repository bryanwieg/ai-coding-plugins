"""The brief's items: their listing, the checks of answers to them, and plan-check on stage files in the old format."""
import json
import subprocess
import sys

import pytest

from pd.rules.items import item_problems, stage_items
from test_run_throughs import PHASE, PLAN_DIR, PLUGIN, make_repo, read


def test_old_format_named(tmp_path):
    """O4: a stage file whose kept entries hold fact fails plan-check with one old-format error saying what to rerun."""
    repo = make_repo(tmp_path)
    doc = read(repo, "01.1.json")
    old = {**doc["brief"], "kept": [{"fact": "after_run", "reason": "reads the suite"}]}
    (repo / PHASE / "01.1.json").write_text(json.dumps({**doc, "brief": old}))
    result = subprocess.run([sys.executable, PLUGIN / "scripts" / "plan-check.py", repo / PLAN_DIR, "--repo", repo],
                            check=False, capture_output=True, text=True)
    assert result.returncode == 1, result.stdout + result.stderr
    rows = [json.loads(x) for x in result.stdout.splitlines()]
    [found] = [x for x in rows if x.get("kind") == "old-format"]
    assert found["level"] == "error" and all(w in found["msg"] for w in ("kept", "fact", "rerun the outline or prepare"))



def test_old_format_done_stage_read(tmp_path):
    """A done stage's brief is history: its kept entries with fact are read with no old-format error."""
    repo = make_repo(tmp_path)
    doc = read(repo, "01.1.json")
    old = {**doc["brief"], "kept": [{"fact": "after_run", "reason": "reads the suite"}]}
    (repo / PHASE / "01.1.json").write_text(json.dumps({**doc, "brief": old, "record": {**doc["record"], "commit": "abc"}}))
    result = subprocess.run([sys.executable, PLUGIN / "scripts" / "plan-check.py", repo / PLAN_DIR, "--repo", repo],
                            check=False, capture_output=True, text=True)
    rows = [json.loads(x) for x in result.stdout.splitlines()]
    assert not [x for x in rows if x.get("kind") == "old-format" or "kept" in x.get("msg", "")], result.stdout

def row(tier, rating):
    return {"tier": tier, "premium": False, "fast": False, "cost": tier,
            "ratings": {k: rating for k in ("coding", "comprehension", "context", "thinking")}}


ROWS = [row(0, 0), row(1, 2)]


def outline(**load):
    facts = {"pattern": {"where": "src/a.py:1"}, "choices": [], "relies_on": [], "semantics": [], "after_run": False,
             "retires": [], **load}
    return {"files": [{"path": "src/a.py", "action": "edit", "lines": "30-150"},
                      {"path": "src/z.py", "action": "delete", "lines": "under 30"}],
            "provides": [], "uses": [], "behaviour": [], "load": facts}


def dims(**over):
    return {"reasoning": 0, "span": 0, "modules": 1, "context_lines": 0, "thinking": 0, **over}


def test_kept_and_candidate_items():
    relied = [{"where": "`lib/base.py:1-5`", "why": "w"}, {"where": "src/util.py:3", "why": "w"}]
    brief = outline(after_run=True, relies_on=relied)
    # span 2 from dimensions plus the 2 relied-on modules counted uncovered reaches comprehension 1, as does after_run
    found = stage_items(ROWS, brief, dims(reasoning=1, span=2, thinking=1), [], [])
    assert [(i["id"], i["kind"], i["rule"], i["file"]) for i in found] == [
        ("k1", "kept", "after_run", ""), ("k2", "kept", "relies_on lib/base", "lib/base.py"),
        ("k3", "kept", "relies_on src/util", "src/util.py"), ("c1", "candidate", "band-edge", "")]
    assert all(i["evidence"] for i in found) and not any(i["rule"] == "no checks" for i in found)


def test_check_and_reader_items():
    rules = [{"files": "src/*.py", "tests": "tests/test_a.py"}, {"files": "docs/*.md", "tests": "tests/test_d.py"}]
    hit = {"file": "tests/test_a.py", "evidence": "imports src.a", "rule": "import"}
    found = stage_items(ROWS, outline(after_run=True), dims(), rules, [hit])
    assert found == [{"id": "t1", "kind": "check", "rule": "src/*.py", "file": "src/a.py",
                      "evidence": "src/a.py matches check rule src/*.py; a check must run tests/test_a.py"},
                     {"id": "r1", "kind": "reader", **hit}]
    assert stage_items([], outline(after_run=True, relies_on=[{"where": "lib/base.py:1", "why": "w"}]),
                       dims(reasoning=1, span=2, thinking=1), rules, [hit]) == found


def answer(id_, verdict, command="", file=""):
    return {"id": id_, "verdict": verdict, "reason": "because", "command": command, "file": file}


def item(id_, kind, file=""):
    return {"id": id_, "kind": kind, "evidence": "e", "rule": "r", "file": file}


def test_answer_ids():
    items = [item("k1", "kept"), item("c1", "candidate")]
    found = item_problems("p/01.1.json", "01.1", items, [answer("k1", "kept"), answer("k1", "kept"),
                                                          answer("k9", "kept")], {"files": [], "checks": []})
    assert [(p["kind"], p["file"], p["where"], p["level"]) for p in found] == [
        (k, "p/01.1.json", "01.1", "error") for k in ("item-unanswered", "item-repeated", "item-unknown")]
    assert "c1" in found[0]["msg"] and "k1" in found[1]["msg"]
    assert all(w in found[2]["msg"] for w in ("k9", "k1, c1"))
    assert item_problems("f", "w", items, [answer("k1", "kept"), answer("c1", "keep")], {"files": [], "checks": []}) == []


CHECKS = ["pytest tests/test_base.py", "pytest tests/test_a.py"]


@pytest.mark.parametrize("it, ans, files, kind", [
    (item("k1", "kept", "lib/base.py"), answer("k1", "covered_by_check", CHECKS[0]), [], None),
    (item("k1", "kept", "lib/base.py"), answer("k1", "kept"), [], None),
    (item("k1", "kept"), answer("k1", "covered_by_check", CHECKS[0]), [], "item-verdict"),
    (item("k1", "kept", "lib/base.py"), answer("k1", "in_checks", CHECKS[0]), [], "item-verdict"),
    (item("k1", "kept", "lib/base.py"), answer("k1", "covered_by_check", CHECKS[1]), [], "item-command"),
    (item("k1", "kept", "lib/base.py"), answer("k1", "covered_by_check", "pytest tests/test_base.py -x"), [],
     "item-command"),
    (item("k1", "kept", "lib/base.py"), answer("k1", "kept", CHECKS[0]), [], "item-command"),
    (item("t1", "check", "src/a.py"), answer("t1", "in_checks", CHECKS[1]), [], None),
    (item("t1", "check", "src/a.py"), answer("t1", "in_checks", "pytest other"), [], "item-command"),
    (item("c1", "candidate"), answer("c1", "fact dropped"), [], None),
    (item("c1", "candidate"), answer("c1", "split"), [], "item-verdict"),
    (item("r1", "reader", "tests/t.py"), answer("r1", "affected", file="src/a.py"), ["src/a.py"], None),
    (item("r1", "reader", "tests/t.py"), answer("r1", "affected", file="plan-gap"), ["src/a.py"], None),
    (item("r1", "reader", "tests/t.py"), answer("r1", "affected", file="tests/t.py"), ["src/a.py"], "item-file"),
    (item("r1", "reader", "tests/t.py"), answer("r1", "affected", file="tests/t.py"), None, None),
    (item("r1", "reader", "tests/t.py"), answer("r1", "affected", file="src/a.py"), None, "item-file"),
    (item("r1", "reader", "tests/t.py"), answer("r1", "not_affected", file="src/a.py"), ["src/a.py"], "item-file"),
    (item("r1", "reader", "tests/t.py"), answer("r1", "not_affected"), ["src/a.py"], None),
])
def test_answer_types(it, ans, files, kind):
    found = item_problems("f", "w", [it], [ans], {"files": files, "checks": CHECKS})
    assert [p["kind"] for p in found] == ([kind] if kind else [])
    assert all(it["id"] in p["msg"] for p in found)
    if kind == "item-verdict":
        assert {"kept": "kept", "check": "in_checks", "candidate": "keep", "reader": "affected"}[it["kind"]] in \
            found[0]["msg"]
