import itertools
import re

from pd.data.records import json_hash
from pd.rules.citations import norm

WARNINGS = {"checks-scope", "code", "existing-type", "length", "load-pattern", "other", "order-hint", "over-limit", "script-tests",
            "shape-near", "spec-numbers"}
RUN_ACTIONS = ("writes", "turns on")  # the test actions whose test the stage's checks must run
LIMITS = {"behaviour": 8, "done_when": 6, "out_of_scope": 5}
CODE_READ_MAX, DESIGN_MAX, GOAL_MAX, SENTENCES_MAX = 8, 4, 250, 6
CODEY = re.compile(r"```|`[^`\n]*(?:==|!=|\bis (?:not )?None\b|\breturn\b|\.get\(|\bfor \w+ in\b|\bif\b|\belse\b|\+=)[^`\n]*`")
PLAN_IDS = re.compile(r"\b[CD]\d{1,3}\b")
PROSE = {"role", "other_reason", "fact", "proves", "why", "how", "before", "after", "text", "evidence", "notes",
         "test_budget"}  # an outline's fields a person or an agent only reads
NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.]\d)")  # 10 but not 100 or v10


def problem(file: str, where: str, kind: str, msg: str) -> dict:
    """A kind in WARNINGS is a warning, any other an error."""
    return {"file": file, "where": where, "kind": kind, "msg": msg,
            "level": "warning" if kind in WARNINGS else "error"}


def strings(x, path=""):
    """(path, text) of each string in x, its path the keys and indexes down to it."""
    if isinstance(x, str):
        yield path, x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from strings(v, f"{path}/{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from strings(v, f"{path}/{i}")


def stage_problems(sid: str, s: dict, ids: set[str], docs: dict[str, str]) -> list[dict]:
    """The problems of stage sid's brief; ids are the plan's decision ids, docs the normalized spec and design.

    The checks against the repository (citations, check scope, over-limit and the load's own citations and
    model_basis warning) depend on the stage's status and the phase in scope, so the services add them."""
    b, file = s["brief"], s["file"]
    quoted = itertools.chain.from_iterable(quote_messages(src, docs) for src in b["context"]["design"])
    quotes = [problem(file, f"{sid}/context/design", "quote", m) for m in quoted]
    codey = [problem(file, sid + path, "code", CODEY.search(text).group(0)[:80])
             for path, text in strings({k: v for k, v in b.items() if k != "checks"})
             if not (path.startswith("/provides") and path.endswith("/shape")) and CODEY.search(text)]
    return [*_lengths(sid, file, b), *_unit_tests(sid, file, b), *quotes, *codey, *_load(sid, file, b),
            *standalone_problems(file, sid, b, ids)]


def _lengths(sid, file, b):
    counts = [(f, len(b[f]), n) for f, n in LIMITS.items()]
    counts += [("code_read", len(b["context"]["code_read"]), CODE_READ_MAX),
               ("design", len(b["context"]["design"]), DESIGN_MAX)]
    goal = [f"goal is {len(b['goal'])} chars > {GOAL_MAX}"] if len(b["goal"]) > GOAL_MAX else []
    msgs = goal + [f"{f} has {count} items > {n}" for f, count, n in counts if count > n]
    return [problem(file, sid, "length", m) for m in msgs]


def _unit_tests(sid, file, b):
    why = [problem(file, sid, "tests", f"unit test {t['test']} needs why_unit")
           for t in b["tests"] if t["kind"] == "unit" and not t.get("why_unit")]
    # a test the stage writes or turns on that no check runs passes the gate unseen; only pytest checks name
    # their tests, so checks through another runner or a project script are not judged
    pytest = [cmd for cmd in b["checks"] if "pytest" in cmd]
    # a tests stage's test that passes only after integration is run by that integration stage's checks
    after = {u["test"] for u in b.get("unrun_tests", [])
             if b.get("kind") == "tests" and u["reason"] == "passes_after_integration"}
    unrun = [problem(file, sid, "tests", f"{t['test']} ({t['action']}) is run by none of the checks")
             for t in b["tests"] if pytest and t["action"] in RUN_ACTIONS
             and t["test"].strip("`").partition("::")[0] not in after
             and not any(selects(cmd, t["test"].strip("`")) for cmd in pytest)]
    return why + unrun


def selects(cmd: str, test: str) -> bool:
    """Whether the check command cmd runs test (a path or path::name): it names the path, and when it selects
    that file's tests by ::name, this test's name. A -k expression also matches module and class names, so a
    check with -k counts as running its file's tests."""
    path, _, name = test.partition("::")
    if path not in cmd:
        return False
    if name and f"{path}::" in cmd:
        return f"{path}::{name.split('[')[0]}" in cmd
    return True


def _quote_found(q, text):
    parts = [norm(x) for x in re.split(r"\.\.\.|…", q)]
    return any(parts) and all(x in text for x in parts if x)


def quote_messages(src: dict, docs: dict[str, str]) -> list[str]:
    """The problem of src's quote in its doc, normalized in docs; none when found or its doc not given."""
    if src["doc"] not in docs:
        return []
    if len(norm(src["quote"])) < 8:
        return [f"quote {src['quote']!r} is too short to locate; copy the words that matter"]
    if _quote_found(src["quote"], docs[src["doc"]]):
        return []
    return [(f"not found in the {src['doc']}: {src['quote'][:100]!r}; copy it exactly, "
             "or mark the words as a paraphrase without quoting them")]


def _load(sid, file, b):
    if "load" not in b:
        missing = "model_basis" not in b
        return [problem(file, sid, "load", "the brief has neither load nor model_basis")] if missing else []
    targets = [problem(file, f"{sid}/behaviour/{i}", "load", f"behaviour item {i} needs a target when the brief has load")
               for i, x in enumerate(b["behaviour"], 1) if "target" not in x]
    named = any("pattern" in x["fact"].lower() for x in b["context"]["code_read"])
    if b["load"]["pattern"] is None and named:
        msg = "load.pattern is null but a code_read fact names a pattern; cite the pattern in load.pattern"
        targets.append(problem(file, f"{sid}/load/pattern", "load-pattern", msg))
    return targets


def standalone_problems(file: str, where: str, data: object, ids: set[str]) -> list[dict]:
    """Problems of data's strings citing a plan.json decision id in ids or the .plan folder."""
    found = []
    for path, text in strings(data):
        m = next((m for m in PLAN_IDS.finditer(text) if m.group(0) in ids), None)
        if m:
            found.append(problem(file, where + path, "standalone", f"uses the plan.json id {m.group(0)}, which the "
                                 "phase file does not define; name the decision instead"))
        if ".plan/" in text:
            found.append(problem(file, where + path, "standalone", "cites the .plan folder; the phase file must stand alone"))
    return found


def with_decision_texts(data: object, decisions: dict[str, str], prose: bool = False) -> object:
    """data with each id of decisions, {id: text}, replaced by its text in the PROSE fields: elsewhere an id may be part
    of a path, a name or a quote."""
    if isinstance(data, dict):
        return {k: with_decision_texts(v, decisions, k in PROSE) for k, v in data.items()}
    if isinstance(data, list):
        return [with_decision_texts(v, decisions, prose) for v in data]
    if not prose or not isinstance(data, str):
        return data
    return PLAN_IDS.sub(lambda m: f"the decision \"{decisions[m[0]]}\"" if m[0] in decisions else m[0], data)


def phase_problems(file: str, brief: dict, ids: set[str]) -> list[dict]:
    counts = [(k, len(re.findall(r"[.!?](?:\s|$)", brief[k]))) for k in ("before", "after")]
    return [*standalone_problems(file, "", brief, ids),
            *[problem(file, k, "length", f"{k} has {n} sentences > {SENTENCES_MAX}") for k, n in counts if n > SENTENCES_MAX]]


def revision_problems(sid: str, s: dict) -> list[dict]:
    revs, rev = s["record"].get("revisions", {}), s["brief"]["revision"]
    bad = [n for n in revs if not n.isdecimal()]
    msgs = [f"stage {sid}: revisions keys {bad} are not revision numbers"] if bad else []
    if str(rev) in revs and revs[str(rev)] != json_hash(s["brief"]):
        msgs.append(f"stage {sid}: the brief changed since revision {rev} was built; raise revision")
    elif any(int(n) > rev for n in revs if n.isdecimal()):
        msgs.append(f"stage {sid}: revision {rev} is lower than a revision already built")
    return [problem(s["file"], sid, "revision", m) for m in msgs]


def spec_number_problems(spec: str, stages: dict, outline: bool) -> list[dict]:
    if outline:  # an outline's briefs hold no behaviour, tests or done_when yet
        return []
    cells = [line for line in spec.splitlines() if line.lstrip().startswith("|")]
    wanted = set(NUMBER.findall(" ".join(cells + re.findall(r"`([^`\n]+)`", spec))))
    briefs = [s["brief"] for s in stages.values()]
    held_text = [t for p, t in strings(briefs) if p.split("/")[2] in ("behaviour", "tests", "done_when")]
    held = set(NUMBER.findall(" ".join(held_text)))
    return [problem("plan.json", "spec", "spec-numbers", f"the spec's {n} is in no brief's behaviour, tests or done_when")
            for n in sorted(wanted - held, key=float)]
