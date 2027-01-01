"""The items a stage's brief answers by id, and the gate on those answers.

An `item` is {id, kind, evidence, rule, file}: id is its kind's letter in LETTERS and a number from 1 in listed order.
rule is a kept item's fact key as `routed` gives it (`relies_on <module>`, `ordering`, ...), else the rule matched; file
the relied-on path, the matched stage file or the reader's path, else empty. A plan-layer reader adds `phase`.

An `item answer` is {id, verdict, reason, command, file}, all strings: command is the `checks` command of a COMMANDED
verdict, else empty; file the affected file, else empty.
"""


import collections
import fnmatch
import itertools

from pd.rules.load import check_covers, needs, relied_on
from pd.rules.pushback import KEEP_NAMES, KEEP_REASONS, held_evidence, routed, worst_case
from pd.rules.stage_checks import problem
from pd.rules.tiers import build_step

LETTERS = {"kept": "k", "check": "t", "candidate": "c", "reader": "r", "proves": "p"}
VERDICTS = {"kept": ("covered_by_check", "kept"), "check": ("in_checks",),
            "candidate": ("fact dropped", "keep"), "reader": ("affected", "not_affected"), "proves": ("covers", "narrower")}
COMMANDED = {"covered_by_check", "in_checks"}  # the verdicts that name a checks command
RELIES = "relies_on "
# rule names the older plugin stored in items that the current one cannot produce, by item kind
RETIRED = {"candidate": {"band-edge", "one-fact", "unconnected", "no-pattern-crossing", "internals-modules"},
           "kept": {"no-pattern", "after_run", "secrets", "permissions"}}


def stage_items(rows: list[dict], brief: dict, dims: dict, rules: list[dict]) -> list[dict]:
    got = _routed(rows, brief, dims)
    kept = [{"evidence": f"raises {f['need']}: {f['text']}", "rule": f["key"], "file": _fact_file(f["key"], got)}
            for f in got["facts"] if f["declared"]]
    held = [{"evidence": held_evidence(name, got["step"]), "rule": name, "file": ""} for name in got["held"]]
    proves = [{"evidence": f"{t['test']} proves: {t['proves']}", "rule": t["test"], "file": ""}
              for t in brief.get("tests", []) if t["action"] == "writes"]
    return (_numbered("kept", kept) + _numbered("check", _check_entries(brief, rules)) + _numbered("candidate", held)
            + _numbered("proves", proves))


def _routed(rows, brief, dims):
    """routed's {facts, held} with the model step and relied modules, an outline at its worst case. No rows (no
    standard row offered) route at step 0, so only t and r items are listed."""
    listed, span = worst_case(brief, dims)
    step = build_step(rows, needs(span)) if rows else 0
    return {**routed(listed, span, step), "step": step, "relied": relied_on(brief)}


def _fact_file(key, got):
    return got["relied"][key[len(RELIES):]] if key.startswith(RELIES) else ""


def matched_rules(brief: dict, rules: list[dict]) -> list[tuple[dict, str]]:
    paths = [f["path"] for f in brief["files"] if f["action"] != "delete"]
    return [(r, p) for r, p in itertools.product(rules, paths) if fnmatch.fnmatch(p, r["files"])]


def _check_entries(brief, rules):
    return [{"evidence": f"{p} matches check rule {r['files']}; a check must run {r['tests']}", "rule": r["files"],
             "file": p} for r, p in matched_rules(brief, rules)]


def _numbered(kind, entries):
    return [{"id": f"{LETTERS[kind]}{n}", "kind": kind, **e} for n, e in enumerate(entries, 1)]


def item_problems(file: str, where: str, items: list[dict], answers: list[dict], scope: dict) -> list[dict]:
    """scope is {files, checks}, its files None at the plan layer."""
    listed = {i["id"]: i for i in items}
    counts = collections.Counter(a["id"] for a in answers)
    unanswered = [("item-unanswered", f"item {i} ({x['evidence']}) is not answered; answer it once")
                  for i, x in listed.items() if not counts[i]]
    repeated = [("item-repeated", f"item {i} is answered {n} times; answer it once")
                for i, n in counts.items() if n > 1 and i in listed]
    unknown = [("item-unknown", f"item {i} is not listed; the listed ids are {', '.join(listed) or 'none'}")
               for i in counts if i not in listed]
    typed = itertools.chain.from_iterable(_typed(listed[a["id"]], a, scope) for a in answers if a["id"] in listed)
    return [problem(file, where, kind, msg) for kind, msg in unanswered + repeated + unknown + list(typed)]


def _typed(item, answer, scope):
    allowed = [v for v in VERDICTS[item["kind"]] if v != "covered_by_check" or item["file"]]
    if answer["verdict"] not in allowed:
        return [("item-verdict", (f"item {item['id']}: verdict {answer['verdict']!r} is not one of "
                                  f"{', '.join(allowed)}"))]
    if item["kind"] == "candidate" and answer["verdict"] == "keep" and answer["reason"] not in KEEP_REASONS:
        return [("item-verdict", f"item {item['id']}: keep takes reason {KEEP_NAMES}, not {answer['reason']!r}")]
    if answer["verdict"] == "narrower":
        return [("item-verdict", f"item {item['id']}: the behaviour checks less than {item['evidence']}; widen it")]
    return _command(item, answer, scope["checks"]) + _file(item, answer, scope["files"])


def _command(item, answer, checks):
    cmd = answer["command"]
    if answer["verdict"] not in COMMANDED:
        return [("item-command", f"item {item['id']}: {answer['verdict']} takes an empty command")] if cmd else []
    if cmd not in checks:
        return [("item-command", f"item {item['id']}: command {cmd!r} is not in checks")]
    if answer["verdict"] == "covered_by_check" and not check_covers([cmd], item["file"]):
        return [("item-command", f"item {item['id']}: command {cmd!r} does not cover {item['file']}")]
    return []


def _file(item, answer, files):
    named = answer["file"]
    if answer["verdict"] != "affected":
        return [("item-file", f"item {item['id']}: {answer['verdict']} takes an empty file")] if named else []
    ok = named == item["file"] if files is None else named in files or named == "plan-gap"
    want = item["file"] if files is None else "a file in the stage's files or plan-gap"
    return [] if ok else [("item-file", f"item {item['id']}: affected file {named!r} is not {want}")]


def older_items(items: list[dict]) -> bool:
    return any(i.get("rule") in RETIRED.get(i.get("kind"), ()) for i in items)


def without_unused_files(answers: list[dict]) -> list[dict]:
    """Only an `affected` answer names a file."""
    return [a if a["verdict"] == "affected" else {**a, "file": ""} for a in answers]


def merged_answers(kept: list[dict], given: list[dict]) -> list[dict]:
    return list(({a["id"]: a for a in kept} | {a["id"]: a for a in given}).values())


def with_cover(items: list[dict], checks: list[str]) -> list[dict]:
    """items as a step lists them once the brief has checks: each k item with a file gains `covered_by`, the checks
    commands the gate accepts for its `covered_by_check`; with none the item is answered `kept`. The stage record's
    items never hold it."""
    return [{**i, "covered_by": [c for c in checks if check_covers([c], i["file"])]}
            if i["kind"] == "kept" and i["file"] else i for i in items]
