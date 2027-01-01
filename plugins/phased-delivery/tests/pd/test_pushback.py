import pytest

from pd.rules.pushback import answer_problems


TOP_STEP = {"phase": "01", "file": "01-one/01.1.json", "held": ["top-step"]}


@pytest.mark.parametrize("answer, reason, open_", [
    ("split", "", False), ("keep", "one contract", False), ("keep", "atomic change", False),
    ("keep", "security boundary", False), ("keep", "tied by one file", True), ("keep", "", True),
    ("keep", "One contract", True), ("keep", " one contract", True), ("pattern found", "one contract", True)])
def test_top_step_candidate_is_answered_by_split_or_a_typed_keep(answer, reason, open_):
    stage = {**TOP_STEP, "brief": {"answers": [{"candidate": "top-step", "answer": answer, "reason": reason}]}}
    found = answer_problems("01.1", stage, gate=True)
    assert [(x["kind"], x["level"]) for x in found] == ([("candidate-unanswered", "error")] if open_ else [])
