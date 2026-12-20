"""The review file the driver writes from a conformance or structure pass's checked report, the findings it waives, and its
problems."""

from pd.data.files import save_json
from pd.data.plan import read_review
from pd.services.gate import review_problems

OPTIONAL = ("size", "kind", "level")  # null in a report, absent in a review file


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
