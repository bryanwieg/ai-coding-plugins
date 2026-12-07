"""The review file the driver writes from a conformance or structure pass's checked report, and its problems."""

from pd.data.files import save_json
from pd.services.gate import review_problems

OPTIONAL = ("size", "kind", "level")  # null in a report, absent in a review file


def write_review(path: str, report: dict) -> None:
    """Write the review file at path: the report's findings, each without `by` or a null optional field, and its
    verdict."""
    findings = [{k: v for k, v in f.items() if k != "by" and not (k in OPTIONAL and v is None)}
                for f in report["findings"]]
    save_json(path, {"findings": findings, "verdict": report["verdict"]})


def report_problems(path: str) -> str:
    """The written review file's problems as `<where>: <msg>; ...`, "" for none."""
    return "; ".join(f"{p['where']}: {p['msg']}" for p in review_problems(path))
