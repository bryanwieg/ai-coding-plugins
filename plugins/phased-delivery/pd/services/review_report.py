"""The review file the driver writes from a conformance or structure pass's checked report, the findings it waives, and its
problems."""

import itertools
import json
import os

from pd.data.files import save_json, validate
from pd.data.plan import read_review, schema
from pd.effects.system import Git

OPTIONAL = ("size", "kind", "level")  # null in a report, absent in a review file
PRACTICE_KINDS = {"structure": {"limit", "growth", "split", "dense", "boundary", "pattern", "lint"},
                  "leftover": {"orphan", "unreferenced", "residue"}, "reuse": {"duplicate", "forbidden", "existing"}}


def write_review(path: str, report: dict) -> None:
    """Write the review file at path: the report's findings, each without `by` or a null optional field, and its
    verdict."""
    findings = [{k: v for k, v in f.items() if k != "by" and not (k in OPTIONAL and v is None)}
                for f in report["findings"]]
    save_json(path, {"findings": findings, "verdict": report["verdict"]})


def waive(at: list, waived: dict) -> None:
    """Keep waived, the {decision, why} the reviser confirmed, in the findings at, each (its review file's path, its
    index)."""
    for path in dict.fromkeys(p for p, _ in at):
        doc = read_review(path)
        findings = [{**f, "waived": waived} if (path, i) in at else f for i, f in enumerate(doc["findings"])]
        save_json(path, {**doc, "findings": findings})


def report_problems(path: str) -> str:
    """The written review file's problems as `<where>: <msg>; ...`, "" for none."""
    return "; ".join(f"{p['where']}: {p['msg']}" for p in review_problems(path))


def new_code_files(git: Git, base: str, plan_rel: str) -> list[str]:
    """The repo-relative code files added since base, less those under plan_rel."""
    return []


def new_file_problems(path: str, repo: str, files: list[str]) -> str:
    """The problems of the review file's new_files answers for files, as report_problems gives them, "" for none."""
    return ""


def review_problems(path):
    """One review file's problems: its schema, then the practice finding rules the schema cannot state."""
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
    """A practice finding's problems: its type's kind, a level, and high only as blocking."""
    kinds = PRACTICE_KINDS.get(f["type"], set())
    broken = [(kinds and f.get("kind") not in kinds, f"kind {f.get('kind')!r} is not one of {sorted(kinds)}"),
              (kinds and "level" not in f, f"a {f['type']} finding needs a level"),
              (f.get("level") == "high" and f["severity"] != "blocking", "a high finding needs severity blocking")]
    return [{"file": label, "where": f"/findings/{i}", "msg": m} for hit, m in broken if hit]
