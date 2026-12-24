"""report.md of a driver call, rendered from its checked report.json for people."""

from pd.render.inputs import bullets


def report_text(kind: str, report: dict) -> str:
    """report.md's text for a checked report of kind: its result or verdict, reason and every files[].path."""
    head = _head(report)
    body = [*_reason(report.get("reason")), *_files(report.get("files")), *_done_when(report.get("done_when")),
            *_verified(report.get("verified")), *_findings(report.get("findings")),
            *(_verdicts(report) if kind == "test-reviewer" else _written(report)), *_list("Deviations", report.get("deviations")), *_list("Handoff", report.get("handoff"))]
    process = report.get("process")
    return "\n\n".join([f"# {kind} report", *head, *body, *([f"## Process\n\n{process}"] if process else [])]) + "\n"


def _head(report):
    if "verdict" in report:
        return [f"Verdict: {report['verdict']}"]
    if "result" not in report:  # a test writer's report has neither
        return []
    level = report.get("level")
    return [f"Result: {report['result']}" + (f" ({level})" if level else "")]


def _written(report):
    """The lists of a test writer's, a curator's or a curator check's report."""
    rows = [("Tests", "tests", "`{test}`: {outcomes}"), ("Covered", "covered", "{outcome}: by {by}"),
            ("Skipped", "skipped", "{outcome}: {why}"), ("Failing", "failing", "`{test}`: {observed}"),
            ("Conventions", "conventions", "{id} {rule} (source: {source}; effect: {effect}; test: {test})"),
            ("Approvals", "approvals", "{kind} `{path}`: {why}"),
            ("Suggestions", "suggestions", "{kind} at {file}:{line}: {change} (saves {comment_lines} comment lines)"),
            ("Checked", "checked", "`{path}`: {verdict} ({why})")]
    sections = []
    for title, key, form in rows:
        sections += _bullets(title, [form.format_map({**x, "outcomes": ", ".join(x.get("outcomes", []))})
                                     for x in report.get(key) or []])
    return sections


def _verdicts(report):
    """A test reviewer's tests: each with its verdict, the checks its cut parts fail, those parts and its reason."""
    return _bullets("Tests", [f"`{x['test']}`: {x['verdict']} (failed checks: {', '.join(map(str, x['failed'])) or 'none'}; "
                              f"cut: {'; '.join(x['cut']) or 'none'}): {x['reason']}" for x in report["tests"]])


def _bullets(title, items):
    return [f"## {title}\n\n" + "\n".join(bullets(items, str))] if items else []


def _list(title, items):
    return _bullets(title, items or [])


def _reason(reason):
    if not reason:
        return []
    paths = ", ".join(reason["paths"]) or "none"
    return [f"## Reason\n\n- Needs: {reason['needs']}\n- Paths: {paths}\n- Why: {reason['why']}"]


def _files(files):
    return _bullets("Files changed", [f"`{x['path']}`: {x['change']}" for x in files or []])


def _done_when(items):
    return _bullets("Done when", [f"{'met' if x['met'] else 'not met'}: {x['item']} ({x['how']})" for x in items or []])


def _verified(verified):
    if not verified:
        return []
    labels = {"ran": "Verified by running", "read": "Verified by reading only", "unverified": "Could not verify"}
    sections = []
    for key, title in labels.items():
        sections += _bullets(title, verified[key])
    return sections


def _findings(found):
    return _bullets("Findings", [_finding(f) for f in found or []])


def _finding(f):
    return (f"{f['severity']} {f['type']} in {f['stage']} at {f['file']}:{f['line']}: {f['action']} "
            f"(evidence: {f['evidence']})")
