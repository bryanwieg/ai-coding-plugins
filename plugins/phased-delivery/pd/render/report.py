import collections
import itertools

from pd.data.records import stage_status
from pd.render.inputs import bullets
from pd.rules.driver import prepared
from pd.rules.review import describe
from pd.rules.split import run_tool


def report(stages: dict, rec: dict, found: list[dict], halt: dict | None, stats: str | None) -> list[str]:
    """The report after its Phase line: found holds the review finding of each entry of rec's findings, in order; stats
    stage-stats.sh's report, None when halted."""
    # commit also marks the same fix's earlier failed attempts, whose edits were undone
    fixed = itertools.chain.from_iterable(_tests_outside(sid, x) for sid, x in _attempts(stages)
                                          if x["result"] == "accepted" and x.get("commit"))
    called = [*_model_attempts(stages), *rec.get("runs", [])]
    prep = ((prepared(rec.get("runs", [])) and "run") or (halt and halt["step"] == "prepare" and "not run (halted)")
            or "skipped (nothing unresolved)")
    return ["Stages:", *bullets(stages.items(), lambda x: f"{x[0]}: {stage_status(x[1])}"),
            "Review findings:", *bullets(zip(rec.get("findings", []), found), lambda x: describe(x[1], x[0]["status"])),
            "Fix test files:", *bullets(fixed, str), *outcome_lines(rec), *curator_lines(rec),
            *_speed_up_lines(rec), *halt_lines(halt),
            f"Prepare: {prep}", builds_line(stages), calls_line(called), time_line(rec, stages),
            reads_line(rec, stages), *([] if stats is None else ["", stats])]


def builds_line(stages: dict) -> str:
    return _tool_counts("Builds", _model_attempts(stages))


def calls_line(entries: list[dict]) -> str:
    return _tool_counts("Calls", entries)


def _tool_counts(title, entries):
    tools = collections.Counter(map(run_tool, entries))
    return f"{title}: claude-code {tools['claude-code']}, codex {tools['codex']}"


def is_call(attempt: dict) -> bool:
    """A recheck gates a restored version with no model call."""
    return attempt.get("origin") != "recheck"


def outcome_lines(rec: dict) -> list[str]:
    """Names each skipped outcome with its reason, so one left without a test is seen at the end of the phase."""
    writer = rec.get("tests", {}).get("writer")
    if not writer:
        return []
    if writer.get("rejected"):
        return [f"Outcome tests: none kept ({writer['rejected']})"]
    return [f"Outcome tests: {writer['written']} written, {len(writer['covered'])} outcome(s) covered by existing tests",
            "Outcomes without a test:", *bullets(writer["skipped"], lambda x: f"{x['outcome']}: {x['why']}")]


def curator_lines(rec: dict) -> list[str]:
    done = rec.get("curator")
    if not done:
        return []
    edits = bullets(done["files"], lambda p: f"{p}: {_check_used(done, p)}")
    return ["Curator edits:", *(edits if done["files"] else ["no text needed an edit"]),
            "Curator approvals:", *bullets(done["approvals"], "{kind} {path}: {why}".format_map),
            "Curator suggestions:", *bullets(done["suggestions"], (
                "{kind} at {file}:{line}: {change} (saves {comment_lines} comment lines)").format_map)]


def _speed_up_lines(rec):
    entries = rec.get("speed_ups", [])
    lines = ["Suite speed-ups:"] if entries else []
    for entry in entries:
        why = f" ({entry['why']})" if entry["why"] is not None else ""
        lines.extend([f"- {entry['result']}{why}",
                      f"  Options: {', '.join(entry['options']) or 'none'}",
                      f"  Removed tests: {', '.join(entry['removed']) or 'none'}",
                      "  Unapplied changes:"])
        lines.extend(f"    {line}" for line in bullets(entry["unapplied"], "{change}: {why}".format_map))
        if entry["folder"] is not None:
            lines.append(f"  Curator records: `{entry['folder']}`. The curator's cost is not in the phase's totals.")
    return lines


def _check_used(done, path):
    if path in done["by_script"]:
        return "checked by the script"
    if path not in done["by_reader"]:
        return "a document, no check"
    return f"checked by {'the suite and ' if done['suite'] == 'passed' else ''}the reader"


def halt_lines(halt: dict | None) -> list[str]:
    if not halt:
        return ["Halt: none"]
    return [f"Halt: {halt['reason']} at {' '.join(filter(None, (halt['step'], halt['stage'])))}",
            f"  {halt['detail']}", f"  Next: {halt['next']}"]


def halted_line(halt: dict) -> str:
    return f"halted at {halt['step']}" + (f" {halt['stage']}" if halt["stage"] else "") + f": {halt['reason']}"


def time_line(rec: dict, stages: dict) -> str:
    """'Time: builds 3m 2s, ...' summed from the records; an entry recorded without times counts as unknown."""
    attempts = [x for _, x in _attempts(stages)]
    modelled = _model_attempts(stages)
    runs = rec.get("runs", [])
    # (step, entries, seconds key); an attempt timed by its call without check_seconds ran no checks
    steps = [("builds", [x for x in modelled if not x["fix"]], "seconds"),
             ("fixes", [x for x in modelled if x["fix"]], "seconds"),
             ("checks", [x for x in attempts if "check_seconds" in x or "seconds" not in x], "check_seconds"),
             ("suite", rec.get("suite", []), "seconds"),
             *((w, [x for x in runs if x["stage"] == w], "seconds") for w in ("prepare", "revise", "stage-review", "review"))]
    parts = [_step_time(name, entries, key) for name, entries, key in steps if entries]
    timed = [x for x in attempts + runs if "model_seconds" in x and "output_tokens" in x]
    if timed:  # the model's own time, out of the calls' wall time above
        total, out = sum(x["model_seconds"] for x in timed), sum(x["output_tokens"] for x in timed)
        parts.append(f"model {total // 60}m {total % 60}s at {out // max(total, 1)} output tokens/s")
    return "Time: " + (", ".join(parts) or "none")


def reads_line(rec: dict, stages: dict) -> str:
    """'Reads: N lines beyond the pack, M test runs in K calls' summed from the attempts and runs recorded with them."""
    entries = _model_attempts(stages) + rec.get("runs", [])
    if not entries:
        return "Reads: none"
    known = [x for x in entries if "beyond_pack" in x and "test_runs" in x]
    unknown = len(entries) - len(known)
    return (f"Reads: {sum(x['beyond_pack'] for x in known)} lines beyond the pack, "
            f"{sum(x['test_runs'] for x in known)} test runs in {len(known)} calls"
            + (f" ({unknown} unknown)" if unknown else ""))


def _step_time(name, entries, key):
    total = sum(x.get(key, 0) for x in entries)
    unknown = sum(key not in x for x in entries)
    return f"{name} {total // 60}m {total % 60}s" + (f" ({unknown} unknown)" if unknown else "")


def _tests_outside(sid, attempt):
    return [f"{sid}: {p}" for p in attempt.get("tests_outside", [])]


def _model_attempts(stages):
    return [x for _, x in _attempts(stages) if is_call(x)]


def _attempts(stages):
    """(stage id, attempt) of every stage's attempts, in stage order."""
    return [(sid, x) for sid, s in stages.items() for x in s["record"].get("attempts", [])]
