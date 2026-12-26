import itertools
import json
import os
import re

from pd.data.files import load_json, save_json, validate
from pd.data.plan import read_review, schema
from pd.data.settings import load_settings
from pd.effects.system import Git
from pd.rules.gate import scope
from pd.rules.load import is_code
from pd.rules.stage_review import without_nulls

PRACTICE_KINDS = {"structure": {"limit", "growth", "split", "dense", "boundary", "pattern", "lint", "comment"},
                  "leftover": {"orphan", "unreferenced", "residue"}, "reuse": {"duplicate", "forbidden", "existing"}}
DEFAULT_KINDS = {"structure": "pattern", "leftover": "residue", "reuse": "existing"}
STRUCTURE_MEASURED = {"limit", "growth", "split", "dense", "boundary", "lint"}  # the kinds the review rules on


def write_review(path: str, report: dict) -> None:
    """Leaves out `by`, which only the driver writes, and null optional fields."""
    findings = [{k: v for k, v in without_nulls(f).items() if k != "by"} for f in report["findings"]]
    answers = {k: report[k] for k in ("new_files", "stage_answers") if k in report}
    save_json(path, {"findings": findings, "verdict": report["verdict"], **answers})


def waive(at: list, waived: dict) -> None:
    """at lists the findings, each (its review file's path, its index); waived is the {decision, why} the reviser
    confirmed."""
    for path in dict.fromkeys(p for p, _ in at):
        doc = read_review(path)
        findings = [{**f, "waived": waived} if (path, i) in at else f for i, f in enumerate(doc["findings"])]
        save_json(path, {**doc, "findings": findings})


def is_test_note(f: dict) -> bool:
    """Whether finding f is the driver's note of a test a fix removed."""
    return f.get("by") == "driver" and (f["type"], f["action"], f.get("level")) == ("test", "note", "medium")


def carried_notes(pdir: str, name: str, fs: list) -> list[dict]:
    """The removed-test notes of the review file name's shelved copies in pdir, once each, that fs lacks."""
    shelved = re.compile(re.escape(name[:-5]) + r"-\d+\.json")
    found = itertools.chain.from_iterable(load_json(os.path.join(pdir, n))["findings"]
                                          for n in sorted(os.listdir(pdir)) if shelved.fullmatch(n))
    notes = {json.dumps(f, sort_keys=True): f for f in found if is_test_note(f)}
    return [f for f in notes.values() if f not in fs]


def report_problems(path: str) -> str:
    """As `<where>: <msg>; ...`, "" for none; ValueError for a missing file."""
    return "; ".join(f"{p['where']}: {p['msg']}" for p in review_problems(path))


def new_code_files(git: Git, base: str, plan_rel: str) -> list[str]:
    """Repo-relative, a renamed file's new path too, less those under plan_rel."""
    added = git.output("diff", "--no-renames", "--diff-filter=A", "--name-only", "-z", base, "HEAD").split("\0")
    return [p for p in scope(added, {"files": []}, False, [], plan_rel)[0] if p and is_code(p)]


def unanswered(path: str, files: list[str]) -> bool:
    """False also for a missing file, and for one with other faults than its answers, which report_problems gives."""
    if not os.path.isfile(path) or any(not p["where"].startswith("/new_files") for p in review_problems(path)):
        return False
    named = _named(_answers(load_json(path)))
    return any(f not in named for f in files)


def new_file_problems(path: str, repo: str, files: list[str], saved: bool = False) -> str:
    """As report_problems gives them. The file's findings must be valid. saved: the review may predate commits that
    removed a file it answered for, so an answer for a file no longer in repo is no problem."""
    doc = load_json(path)
    answers = _answers(doc)
    named = _named(answers)
    miscounted = [f"/new_files: {f} needs one answer, has {named.count(f)}" for f in files if named.count(f) != 1]
    gone = [f for f in named if saved and isinstance(f, str) and not os.path.isfile(os.path.join(repo, f))]
    unlisted = [f"/new_files/{i}: {f} is not one of the new code files" for i, f in enumerate(named)
                if f not in files and f not in gone]
    checked = [(i, _answer_problem(a, repo, doc["findings"])) for i, a in enumerate(answers) if named[i] in files]
    return "; ".join([*miscounted, *unlisted, *(f"/new_files/{i}: {named[i]}: {msg}" for i, msg in checked if msg)])


def stage_answer_problems(doc: dict, carried: dict[str, dict]) -> str:
    """As report_problems gives them, of doc's rulings on the carried findings. The findings must be valid."""
    if "stage_answers" not in doc:
        return "/stage_answers: missing, it takes one ruling per carried finding, [] for none"
    answers = doc["stage_answers"]
    malformed = validate(answers, schema("review")["properties"]["stage_answers"])
    if malformed:
        return "; ".join(f"/stage_answers{where}: {msg}" for where, msg in malformed)
    named = [a["id"] for a in answers]
    linked = [a["finding"] for a in answers]
    miscounted = [f"/stage_answers: {c} needs one ruling, has {named.count(c)}" for c in carried if named.count(c) != 1]
    unknown = [f"/stage_answers/{i}: {c} is not a carried finding" for i, c in enumerate(named) if c not in carried]
    shared = [f"/stage_answers/{i}: {named[i]}: finding {n} already has a carried ID"
              for i, n in enumerate(linked) if n is not None and linked.index(n) != i]
    checked = [(i, _link_problem(a, doc["findings"])) for i, a in enumerate(answers)]
    return "; ".join([*miscounted, *unknown, *shared,
                      *(f"/stage_answers/{i}: {named[i]}: {msg}" for i, msg in checked if msg)])


def link_carried(doc: dict, carried: dict[str, dict]) -> dict:
    """doc with the carried ID on each finding a ruling links; an `unresolved` ruling with no link gets the stage's
    finding. The rulings must have passed stage_answer_problems."""
    findings = list(doc["findings"])
    for ruling in doc["stage_answers"]:
        carried_id, index = ruling["id"], ruling["finding"]
        if index is not None:
            asked = {"action": "question"} if ruling["verdict"] == "question" else {}
            findings[index] = {**findings[index], "carried_id": carried_id, **asked}
        elif ruling["verdict"] == "unresolved":
            found = carried[carried_id]["finding"]
            # a stage review may leave out what _practice_problems requires of these types
            needed = {"level": "low", "kind": DEFAULT_KINDS[found["type"]]} if found["type"] in DEFAULT_KINDS else {}
            findings.append({**needed, **found, "carried_id": carried_id})
    return {**doc, "findings": findings}


def _link_problem(ruling, findings):
    verdict, index = ruling["verdict"], ruling["finding"]
    if verdict in ("resolved", "dismissed"):
        return "" if index is None else f"{verdict} takes a null finding"
    if index is None:
        return "" if verdict == "unresolved" else f"{verdict} needs the index of a finding"
    if index >= len(findings):
        return f"finding {index} is not in the review"
    action, stage = findings[index]["action"], findings[index]["stage"]
    fixable = action == "plan-gap" or action in ("fix", "remove") and stage != "phase"
    return "" if verdict != "fix" or fixable else "fix needs a finding with action plan-gap, or fix or remove on a stage"


def _answers(doc):
    given = doc.get("new_files")
    return given if isinstance(given, list) else []


def _named(answers):
    return [a.get("file") if isinstance(a, dict) else None for a in answers]


def _answer_problem(answer, repo, findings):
    if validate(answer, schema("review")["properties"]["new_files"]["items"]):
        return "the answer does not match its schema"
    file, closest, index = answer["file"], answer["closest_file"], answer["finding"]
    if answer["verdict"] == "merge":
        cited = findings[index] if index is not None and index < len(findings) else {}
        blocks = (cited.get("type"), cited.get("severity"), cited.get("file")) == ("unneeded-code", "blocking", file)
        return "" if blocks and answer["requirement"] is None and closest is None else (
            "merge needs the index of a blocking `unneeded-code` finding on the file, and a null requirement and "
            "closest_file")
    given = (answer["requirement"] or "").strip() and index is None
    return "" if given and _other_file(repo, file, closest or "") else (
        "needed needs a requirement, a closest_file that is another existing file, relative to the repository and "
        "inside it, and a null finding")


def _other_file(repo, file, closest):
    """closest is relative to repo, and must stay inside it with links followed."""
    full, root = os.path.join(repo, closest), os.path.realpath(repo)
    if os.path.isabs(closest) or not os.path.isfile(full):
        return False
    real = os.path.realpath(full)
    return os.path.commonpath([root, real]) == root and real != os.path.realpath(os.path.join(repo, file))


def structure_measured(ctx, stages: dict, rec: dict, plan_rel: str) -> tuple[list[dict], list[str]]:
    """(findings of the structure pass's kinds, paths not measured). rec is the phase's record; its preexisting files
    and those under plan_rel are left out."""
    inside = plan_rel + "/"
    briefs = [s["brief"] for s in stages.values()]
    files = itertools.chain.from_iterable(b["files"] for b in briefs)
    paths = list(dict.fromkeys(f["path"] for f in files
                               if f["path"] not in rec["preexisting"] and not (f["path"] + "/").startswith(inside)))
    measurer = ctx.gate.measurer
    existing = measurer.plan_existing(ctx.plan_dir)
    scopes = [measurer.stage_scope(b, existing) for b in briefs]
    merged = {"allow": list(itertools.chain.from_iterable(s["allow"] for s in scopes)),
              "contract_paths": sorted(set(itertools.chain.from_iterable(s["contract_paths"] for s in scopes))),
              "provided": sorted(set(itertools.chain.from_iterable(s["provided"] for s in scopes)))}
    result = measurer.measure(ctx.top, rec["start_commit"], paths, load_settings(ctx.top, ctx.plan_dir), merged)
    return [f for f in result["findings"] if f["kind"] in STRUCTURE_MEASURED], result["not_measured"]


def review_problems(path):
    """ValueError for a missing file. The practice rules, which the schema cannot state, are checked once it passes."""
    label = os.path.basename(path)
    if not os.path.isfile(path):
        raise ValueError(f"missing {path}")
    try:
        with open(path) as f:
            data = json.load(f)
    except ValueError as e:
        return [{"file": label, "where": "/", "msg": f"not valid JSON: {e}"}]
    found = [{"file": label, "where": w or "/", "msg": m} for w, m in validate(data, schema("review"))]
    return found or list(itertools.chain.from_iterable(_practice_problems(label, i, f)
                                                   for i, f in enumerate(data["findings"])))


def _practice_problems(label, i, f):
    kinds = PRACTICE_KINDS.get(f["type"], set())
    broken = [(kinds and f.get("kind") not in kinds, f"kind {f.get('kind')!r} is not one of {sorted(kinds)}"),
              (kinds and "level" not in f, f"a {f['type']} finding needs a level"),
              (f.get("level") == "high" and f["severity"] != "blocking", "a high finding needs severity blocking")]
    return [{"file": label, "where": f"/findings/{i}", "msg": m} for hit, m in broken if hit]
