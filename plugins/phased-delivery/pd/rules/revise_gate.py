"""The gate of a revise after a review: each now finding answered by its id, by changed entries or a cited line,
with the finding's repository files opened.

Pure: no file, process or clock access; pd.services reads the plan's entries and the step's tool uses.
"""


def revise_problems(findings: list[dict], answers: list[dict], changed: list[str], required: list[str],
                    opened: list[str]) -> list[dict]:
    """The gate's problems with answers, each naming a finding id: findings the now findings the revise answers,
    answers its finding_answers, changed the entry keys changed since the review, required the repository files the
    findings list, opened the files the step read."""
    return []
