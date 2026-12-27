import collections

from pd.rules.gate import scope

OPTIONAL = ("size", "kind", "level")  # null in a report's finding, absent in a stored one


def review_items(brief: dict, pairs: list[dict]) -> list[dict]:
    behaviours = [f"given {b['given']}; when {b['when']}; then {b['then']}" for b in brief["behaviour"]]
    provided = [f"the stage provides {c['name']}: {c['shape']}" for c in brief["provides"]]
    used = [f"the stage uses {name}" for name in brief["uses"]]
    return [*_rows("s", "similar", [_pair(p) for p in pairs]), *_rows("b", "behaviour", behaviours),
            *_rows("c", "contract", provided + used), *_rows("d", "done_when", brief["done_when"])]


def _rows(letter, kind, texts):
    return [{"id": f"{letter}{n}", "kind": kind, "evidence": evidence} for n, evidence in enumerate(texts, 1)]


def _pair(p):
    return (f"{p['name']} ({p['file']}:{p['line']}) resembles {p['match_name']} "
            f"({p['match_file']}:{p['match_line']}), score {p['score']}")


def answer_problems(answers: list[dict], ids: list[str]) -> list[str]:
    counts = collections.Counter(a["id"] for a in answers)
    unanswered = [f"{i} is not answered; answer it once" for i in ids if not counts[i]]
    repeated = [f"{i} is answered more than once; answer it once" for i, n in counts.items() if n > 1 and i in ids]
    unlisted = [f"{i} is not listed; remove its answer" for i in counts if i not in ids]
    unchecked = [f"{a['id']} is not checked; check it" for a in answers if a["verdict"] == "not-checked"]
    return unanswered + repeated + unlisted + unchecked


def review_step(found: dict[str, dict], files: list[str], revised: bool) -> tuple[str, list[str]]:
    """After the single revision, a finding that needs another revision triggers a restore."""
    asked = [i for i, f in found.items() if f["action"] == "question"]
    if asked:
        return "question", asked
    changes = {i: f for i, f in found.items() if f["action"] in ("fix", "remove", "plan-gap")}
    brief = {"files": [{"path": path} for path in files]}
    if any(f["action"] == "plan-gap" or scope(f["fix_paths"], brief, False, [], "")[0] for f in changes.values()):
        return _revision(revised), list(changes)
    return ("repair" if changes else "commit"), list(changes)


def _revision(revised):
    return "restore" if revised else "revise"


def repair_step(answers: list[dict], passed: bool, revised: bool) -> str:
    if not passed or any(a["verdict"] == "needs-files" for a in answers):
        return _revision(revised)
    return "commit"


def open_rows(asked: dict[str, dict], answers: list[dict], passed: bool) -> list[dict]:
    given = {a["id"]: a for a in answers}
    fixed = [a["id"] for a in answers if passed and a["verdict"] == "fixed"]
    return [{"id": i, "finding": _widened(without_nulls(f), given.get(i)), **_outcome(given.get(i), passed)}
            for i, f in asked.items() if i not in fixed]


def without_nulls(finding: dict) -> dict:
    """Stored findings omit optional fields that reports express as null."""
    return {k: v for k, v in finding.items() if k not in OPTIONAL or v is not None}


def _widened(finding, answer):
    named = answer["paths"] if answer and answer["verdict"] == "needs-files" else []
    return {**finding, "fix_paths": finding["fix_paths"] + [p for p in named if p not in finding["fix_paths"]]}


def _outcome(answer, passed):
    if answer is None:
        return {"disposition": "unresolved", "tried": "no repair by the builder settled it"}
    failed = "" if passed else "; its repair did not pass"
    return {"disposition": "disputed" if answer["verdict"] == "disputed" else "unresolved",
            "tried": f"the builder answered {answer['verdict']}: {answer['reason']}{failed}"}


def outside_brief(before: dict, after: dict, stage_path: str) -> list[str]:
    """Ignore rendered Markdown and driver-owned records when checking the reviser's edits."""
    paths = [p for p in sorted({*before, *after}) if p != "plan.md" and p.split("/")[-1] != "phase.md"]
    return [p for p in paths if authored(before.get(p), p == stage_path) != authored(after.get(p), p == stage_path)]


def authored(doc, own: bool = False):
    free = ("record", "brief") if own else ("record",)
    return {k: v for k, v in doc.items() if k not in free} if isinstance(doc, dict) else doc
