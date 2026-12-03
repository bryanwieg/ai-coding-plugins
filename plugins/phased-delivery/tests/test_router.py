import json
import os
from pathlib import Path
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import router  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "routing-table.json"
TABLE = router.load_table(FIXTURE)


def offered(*left_out):
    return [c for c in TABLE["candidates"] if c["model"] not in left_out]


def needs(coding=0, comprehension=0, context=0, thinking=0):
    return {"coding": coding, "comprehension": comprehension, "context": context, "thinking": thinking}


def pick(role="build", wants=None, request=None, candidates=None, observed=None):
    result = router.route(offered("Model G") if candidates is None else candidates, role,
                          wants or needs(), request or {}, observed or {})
    return result["name"], result


def test_match_and_choice():
    # every need 0: the cheap candidate; B has its levels at a higher cost, and would win on time if kept
    assert pick()[0] == "Model A (high)"
    # D is cheapest by expected cost but over 1.5 times the fastest expected time
    assert pick(wants=needs(coding=1))[0] == "Model C (medium)"
    # the top candidate's failure repeats it: 74 + 0.4 x 110 = 118 beats 110 + 0.4 x 110 = 154
    prices = {"Model C (medium)": (74.0, 4.7), "Model C (high)": (110.0, 6.4)}
    priced = [{**c, "cost_rel": prices[c["name"]][0], "time_rel": prices[c["name"]][1]}
              for c in TABLE["candidates"] if c["name"] in prices]
    assert pick(wants=needs(coding=1), candidates=priced)[0] == "Model C (medium)"
    # F's null intelligence meets no need, even a need of 0
    assert pick(wants=needs(coding=2))[0] == "Model C (high)"
    # a row the tool offers changes the choice; one it does not plays no part
    assert pick(candidates=offered())[0] == "Model G (high)"
    # one thinking item: coding 1 or more, then the same model one level up
    name, result = pick(wants=needs(thinking=1))
    assert name == "Model C (high)" and "one level up from Model C (medium)" in result["why"]
    # never above high
    assert pick(wants=needs(coding=2, thinking=1))[0] == "Model C (high)"
    # no candidate qualifies: the highest levels on the unmet need, said in why
    name, result = pick(wants=needs(coding=2, comprehension=2), candidates=offered("Model C", "Model G"))
    assert name == "Model A (high)" and "unmet: comprehension" in result["why"]
    with pytest.raises(ValueError, match="offers no candidate"):
        router.route([c for c in TABLE["candidates"] if c["effort"] == "xhigh"], "build", needs(), {}, {})


def test_escalation_and_premium():
    coding = needs(coding=1)
    assert pick(wants=coding, request={"up": 1})[0] == "Model C (high)"
    # with no standard candidate left the last repeats, unless a second step may take premium
    assert pick(wants=coding, request={"up": 2})[0] == "Model C (high)"
    assert pick(wants=coding, request={"up": 1, "premium_cap_usd": 5})[0] == "Model C (high)"
    name, result = pick(wants=coding, request={"up": 2, "premium_cap_usd": 1.0})
    assert name == "Model Fable (medium)" and result["premium"] and result["cap_usd"] == 1.0
    assert pick(wants=coding, request={"up": 3, "premium_cap_usd": 5})[0] == "Model Fable (medium)"
    assert pick(wants=coding, request={"down": 1})[0] == "Model D (high)"
    assert pick(wants=coding, request={"down": 3})[0] == "Model D (high)"
    assert pick(request={"up": 1})[0] == "Model D (high)"
    # a session locked to Fable with no room in the Fable budget is refused for every role
    fable = [c for c in TABLE["candidates"] if c["premium"]]
    for role in ("build", "pass", "review", "top"):
        with pytest.raises(ValueError, match="only premium candidates are offered"):
            pick(role, candidates=fable)
    assert pick("review", candidates=fable, request={"premium_cap_usd": 5})[1]["cap_usd"] == 5


def test_roles_caps_observed(tmp_path):
    assert os.environ["XDG_CONFIG_HOME"].startswith(str(tmp_path))
    name, result = pick("pass", needs(coding=2, thinking=2))
    assert name == "Model C (medium)" and result["needs"] == router.PASS_NEEDS
    assert (result["cap_tokens"], result["cap_usd"]) == (400000, 1.6)
    name, result = pick("review")
    assert name == "Model C (high)" and result["cap_tokens"] == 1000000
    assert pick("top")[0] == "Model C (high)"
    assert pick("top", request={"premium_cap_usd": 5})[0] == "Model Fable (medium)"
    assert pick(request={"prompt_tokens": 20000, "change_lines": 50})[1]["cap_tokens"] == 600000
    assert pick(request={"prompt_tokens": 100000, "change_lines": 200})[1]["cap_tokens"] == 1500000
    assert (pick()[1]["cap_tokens"], pick()[1]["cap_usd"]) == (150000, 0.25)
    assert pick()[1]["needs"] == needs()
    # observed levels replace the intelligence level for comprehension and context
    path = tmp_path / "observed-levels.json"
    assert router.load_observed(path) == {}
    path.write_text(json.dumps({"checked": "2026-12-03", "min_builds": 15, "candidates": {
        "Model F high": {"comprehension": 2, "context": 1, "builds": 31}}}))
    name, result = pick(wants=needs(coding=2, comprehension=2), observed=router.load_observed(path))
    assert name == "Model F (high)" and result["levels"]["comprehension"] == 2
    bad = tmp_path / "table.json"
    bad.write_text(json.dumps({k: v for k, v in TABLE.items() if k != "fingerprint"}))
    with pytest.raises(ValueError, match="fingerprint"):
        router.load_table(bad)
    bad.write_text(json.dumps(dict(TABLE, candidates=[{"model": "x"}])))
    with pytest.raises(ValueError, match=r"candidates\[0\]\.creator"):
        router.load_table(bad)
