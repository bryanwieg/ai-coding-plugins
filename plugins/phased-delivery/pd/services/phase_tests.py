import os
import re
import shlex

from pd.data.files import load_json, save_json
from pd.data.plan import is_test
from pd.data.settings import load_settings
from pd.effects.baseline import Baseline
from pd.effects.snapshots import working_tree
from pd.measure import test_assertions
from pd.measure.lint import lint_findings
from pd.rules.case_limit import added_cases, case_refusal, phase_limit
from pd.rules.gate import added_tests, outside_folder, scope
from pd.rules.phase_tests import drop_test, reviewer_verdicts, stage_tests, writer_problems
from pd.rules.split import run_tool
from pd.services.branch_cases import open_charges
from pd.services.calls import call, record_charged, route
from pd.services.carried import NAMES
from pd.services.case_count import count_cases, matches_removal
from pd.services.inputs import accepted_removals, places_left, writer_report
from pd.services.review_report import table_action, write_review
from pd.services.run_context import (Halt, changed, file_owners, gated, guarded, mark_left, phase_number, phase_record,
                                     plan_rel, read_stages, restore, say)
from pd.services.suite import pending_suite

CONVENTIONS = "CONVENTIONS.md"
CAPPED = 8  # the exit of a call stopped at its cost cap
DECIDES = re.compile(r"`?(?:\./)?([\w./-]+):(\d+)")  # a part's `decides`: file:line, then the line's text
READ_TOOLS = ("Read", "Grep", "Glob")  # planner_call's PLANNING_TOOLS; importing it would make an import cycle
VERDICTS = ("keep", "cut", "remove")
WRITER_ASK = {"label": "test-writer", "kind": "test-writer", "sid": None, "extra": [], "keep_briefs": False,
              "what": "test-writer", "flags": {}, "session": {"mode": "new"}}
# test-writer.md says nothing of cuts, so the request is stated whole
CUT_REQUEST = ("- Cut request: the test reviewer cut parts of the tests you wrote. Remove each part listed below from "
               "its test and keep the rest; change no other test; report the tests as they now stand.")
LINT_REQUEST = ("- Lint request: a linter reports each line below, on lines you added to the tests. Fix each without "
                "changing what its test checks; report the tests as they now stand.")


def test_step(ctx, action) -> dict:
    """The `run` step gives {failed: [selector]}, every other step {}. Adds the step to phase.json's record.tests.done.
    Raises Halt."""
    step = action.args["step"]
    tests = phase_record(ctx).get("tests", {"done": [], "writer": None, "reviewer": None})
    writer = _write(ctx) if step == "write" else tests["writer"]
    reviewer = _review(ctx, tests) if step == "review" else tests["reviewer"]
    result = {"failed": _run(ctx, writer, (reviewer or {}).get("removed", []))} if step == "run" else {}
    path = os.path.join(ctx.pdir, "phase.json")
    phase = load_json(path)  # read after the write step, whose calls add runs
    record = {**phase["record"], "tests": {**tests, "done": [*tests["done"], step], "writer": writer,
                                                "reviewer": reviewer}}
    save_json(path, {**phase, "record": record})
    return result


def _review(ctx, tests):
    writer = tests["writer"]
    if not writer or writer.get("rejected") or not writer["written"]:
        say("tests: no new tests to review; no test-reviewer call")
        return None
    new, curated = _reviewable(ctx, writer)
    if curated and not new:
        say("tests: the curator removed all reported tests; no test-reviewer call")
        return None
    if not ctx.settings.get("test_review", True):
        say("tests: test_review is false; no test-reviewer call")
        _amend(ctx, writer, ([], []), writer, curated)
        return None
    pair = {**route(ctx, "test-reviewer", {}, {"work": phase_number(ctx)}), "tools": READ_TOOLS}
    ask = {**WRITER_ASK, "label": "test-reviewer", "kind": "test-reviewer", "what": "test-reviewer"}
    res = _reviewer_call(ctx, ask, pair)
    pair = res["pair"]
    verdicts = {} if res["rejected"] else reviewer_verdicts(res["report"], new)
    removed = [t for t, entry in verdicts.items() if entry["verdict"] == "remove"]
    cuts = [entry for entry in verdicts.values() if entry["verdict"] == "cut"]
    cut = _amend(ctx, writer, (removed, cuts), pair, curated)
    counts = {v: sum(entry["verdict"] == v for entry in verdicts.values()) for v in VERDICTS}
    say(f"tests: reviewed: {', '.join(f'{v} {n}' for v, n in counts.items())}")
    return {"model": pair["model"], "effort": pair["effort"], "tokens": _total([res], "tokens"),
            "cost": _total([res], "cost"), "seconds": res["seconds"], "verdicts": counts, "removed": removed,
            "rejected": res["rejected"] or cut}


def _reviewable(ctx, writer):
    _, report = writer_report(ctx, writer)
    reported = [entry["test"] for entry in report["tests"]]
    removed = accepted_removals(phase_record(ctx))
    curated = [test for test in reported if matches_removal(test, removed)]
    return [test for test in reported if test not in curated], curated


def _reviewer_call(ctx, ask, pair):
    """`rejected` says why the call does not count, else it is empty; the paths the call changed are already put
    back."""
    res = _charged(ctx, ask, pair)
    paths = res["protected"]
    capped = "the test-reviewer call reached its cost cap" if res["exit"] else ""
    broke = [*([f"it changed a path: {', '.join(paths)}"] if paths else []),
             *(f"it read a denied path: {p}" for p in res["denied"])]
    rejected = capped or (broke[0] if broke else "")
    if rejected:
        say(f"tests: the test-reviewer call is rejected: {rejected}")
    return {**res, "rejected": rejected}


def _remove(ctx, removed):
    for test in removed:
        path, name = test.split("::", 1)
        full = os.path.join(ctx.top, path)
        with open(full) as f:
            text = f.read()
        kept = gated(f"remove test {test}", drop_test, path, text, name)
        if _writer_created(ctx, path) and not added_tests({path: ("", kept)}):
            os.remove(full)
            continue
        with open(full, "w") as f:
            f.write(kept)


def _writer_created(ctx, path):
    commit = phase_record(ctx)["tests"]["writer"]["commit"]  # None when the writer changed no file
    return bool(commit) and ctx.git.show(f"{commit}^", path) is None


def _amend(ctx, writer, verdicts, pair, curated):
    """verdicts holds removed tests and cuts, in that order. Update writer usage in place and commit the surviving
    edits under the accepted call's pair. Return an empty string unless the resumed call was rejected."""
    removed, cuts = verdicts
    _remove(ctx, removed)
    lines = [f"- Cut from `{x['test']}` (fails checks {', '.join(map(str, x['failed']))}): {'; '.join(x['cut'])}"
             for x in cuts]
    lint = [f"- {_report_line(x)}" for x in _lint(ctx, writer)]
    extra = [*([CUT_REQUEST, *lines] if cuts else []), *([LINT_REQUEST, *lint] if lint else [])]
    mark_left(ctx)  # the removals, and what a linter wrote, are no edits of the user's
    resumed = _cut(ctx, writer, extra, [*removed, *curated]) if extra else None
    if resumed:
        writer.update({key: _total([writer, resumed], key) for key in ("tokens", "cost", "seconds")})
        writer["calls"] = writer.get("calls", 1) + 1
    cut = resumed["rejected"] if resumed else ""
    _kept(ctx, resumed["pair"] if resumed and not cut else pair, "", "revised after their review")
    return cut


def _cut(ctx, writer, extra, removed):
    """A call that is rejected, or that leaves refused cases, is undone."""
    record = phase_record(ctx)
    runs = [r for r in record["runs"] if r["stage"] == "test-writer"
            and r["model"] == writer["model"] and r["effort"] == writer["effort"]]
    held, folder = run_tool(runs[-1]), os.path.join(ctx.plan_dir, writer["folder"])
    pair = route(ctx, "test-writer", {}, {"work": phase_number(ctx)}, held=held)
    _, report = writer_report(ctx, writer)
    tests = [t["test"] for t in report["tests"] if t["test"] not in removed]
    baseline = guarded(Baseline, ctx.git, ctx.plan_dir, [ctx.work])
    try:
        res = _writer_call(ctx, _again(extra, tests, folder if pair["tool"] == held else None), pair)
        refused = [] if res["rejected"] else (_drop_restored(ctx, res["before"], removed)
                                              or _refused_cases(ctx, f"{writer['commit']}^"))
        result = {**res, "rejected": res["rejected"] or "; ".join(refused)}
        if result["rejected"]:
            say(f"tests: the writer's resumed call is undone: {result['rejected']}")
            _restore_amendment(ctx, baseline, record.get("preexisting", []))
    finally:
        baseline.close()
    mark_left(ctx)
    return result


def _restore_amendment(ctx, baseline, preexisting):
    claimed = set(phase_record(ctx).get("preexisting", [])) - set(preexisting)
    kept = {"files": [{"path": path.rstrip("/")} for path in claimed]}
    # Restoring an ignore file can reveal a path the call created.
    while paths := scope(guarded(baseline.changed), kept, False, [], plan_rel(ctx))[0]:
        guarded(baseline.restore, paths)


def _drop_restored(ctx, before, removed):
    """Delete each removed test the writer's later call brought back, in its file or another, and each file the removals
    deleted that it brought back without a test. before is the tree that call started from. Returns why the tree it left
    cannot be read, else nothing."""
    try:
        tree = working_tree(ctx.git, _written(ctx))
    except RuntimeError as e:
        return [f"test cases not counted: {e}"]
    names = {t.partition("::")[2] for t in removed}
    restored = [t for t in _defined_since(ctx, before, tree) if t.partition("::")[2] in names]
    if restored:
        say(f"tests: the writer's resumed call brought removed tests back; deleted again: {', '.join(restored)}")
    _remove(ctx, restored)
    for path in {t.partition("::")[0] for t in removed}:
        full = os.path.join(ctx.top, path)
        if os.path.isfile(full) and ctx.git.show(before, path) is None and not _tests_in(ctx, path):
            os.remove(full)
    return []


def _tests_in(ctx, path):
    with open(os.path.join(ctx.top, path)) as f:
        return added_tests({path: ("", f.read())})


def _again(extra, tests, after):
    """after is the folder of the session to resume, None for a new one. A new session, one started by a move too, is
    told the tests the tree holds."""
    told = [(f"- The tree holds these tests of an earlier test-writer call: {', '.join(tests) or 'none'}. Change them in "
             "place, write none of them a second time, and report them with the ones you add.")]
    if after is None:
        return {**WRITER_ASK, "extra": [*extra, *told]}
    return {**WRITER_ASK, "extra": extra, "moved_extra": told, "session": {"mode": "resume", "after": after}}


def _lint(ctx, writer):
    """Only the lines added since the parent of the writer's commit count; empty when the writer made no commit or no
    linter is set."""
    commit = writer and writer["commit"]
    linters = load_settings(ctx.top, ctx.plan_dir)["linters"]
    if not (commit and linters):
        return []
    parent = f"{commit}^"
    paths = [p for p in ctx.git.changed_since(parent) if is_test(p) and os.path.isfile(os.path.join(ctx.top, p))]
    result = lint_findings(ctx.top, paths, linters, lambda p: ctx.git.show(parent, p))
    for reason in result["reasons"]:
        say(f"tests: not linted: {reason}")
    return result["findings"]


def _report_line(lint):
    return f"{lint['file']}:{lint['line']}: {lint['detail']}"


def _write(ctx):
    """None when no writer call was made. A failing report is sent back once."""
    number = phase_number(ctx)
    outcomes = [x["id"] for x in load_json(os.path.join(ctx.plan_dir, "plan.json"))["outcomes"]
                if x.get("phase") == number]
    if not outcomes:
        say("tests: no plan outcome names the phase; no writer call")
        return None
    if not places_left(ctx):
        say(f"tests: the phase's allowance of new test cases ({phase_limit(ctx.settings)}) is used up; no writer call")
        return None
    pair = route(ctx, "test-writer", {}, {"work": number})
    first = _writer_call(ctx, WRITER_ASK, pair)
    problems = _checked(ctx, first, outcomes)
    if problems:
        say(f"tests: the writer's report fails its check; sent back: {'; '.join(problems)}")
    pair = first["pair"]
    held = pair["tool"]
    pair = route(ctx, "test-writer", {}, {"work": number}, held=held) if problems else pair
    again = _again([f"- The last report's problems: {'; '.join(problems)}"],
                   ctx.gate.added_tests(phase_record(ctx)["preexisting"]), first["folder"] if pair["tool"] == held else None)
    tried = [first, *([_writer_call(ctx, again, pair)] if problems else [])]
    pair = tried[-1]["pair"]
    still = _checked(ctx, tried[-1], outcomes) if problems else []
    failed = f"the report fails its check again: {'; '.join(still)}" if still else ""
    rejected = tried[-1]["rejected"] or failed
    written = [] if rejected else ctx.gate.added_tests(phase_record(ctx)["preexisting"])
    kept = {"written": len(written), "rejected": rejected, "commit": _kept(ctx, pair, rejected, "written"),
            "folder": os.path.relpath(tried[-1]["folder"], ctx.plan_dir)}
    return _record(tried, pair, kept)


def _writer_call(ctx, ask, pair):
    """`rejected` says why the call does not count, else it is empty."""
    res = _charged(ctx, ask, pair)
    paths = _written(ctx)
    other = [f"it changed a path it may not: {', '.join(res['protected'])}"] if res["protected"] else []
    other += [f"it changed a non-test file: {p}" for p in paths if not (is_test(p) or p == CONVENTIONS)]
    required = set(stage_tests(read_stages(ctx))[0])
    other += [f"it changed a tests stage's test file: {p}" for p in paths if p in required]
    capped = "the test-writer call reached its cost cap" if res["exit"] else ""
    return {**res, "rejected": capped or (other[0] if other else "")}


def _charged(ctx, ask, pair):
    """Halts when the call failed to run; one stopped at its cost cap did run."""
    res = call(ctx, ask, pair)
    if res["exit"] not in (0, CAPPED):
        raise Halt("build-error", res["stderr"])
    record_charged(ctx, ask["what"], res["pair"], res, {})
    return res


def _checked(ctx, res, outcomes):
    if res["rejected"]:
        return []
    new = ctx.gate.added_tests(phase_record(ctx)["preexisting"])
    # test_assertions takes a method as `Class.name`
    named = {t: t.split("::", 1) for t in new}
    assertions = {t: test_assertions(ctx.top, path, name.replace("::", ".")) for t, (path, name) in named.items()}
    covered = stage_tests(read_stages(ctx))[1]
    return writer_problems(res["report"], outcomes, assertions, _refused_cases(ctx, "HEAD"), covered)


def _refused_cases(ctx, base):
    """base is the commit before the writer's first call. A tree of the writer's that cannot be counted is a refusal; a
    commit that cannot be counted halts."""
    old = gated("count the test cases", count_cases, ctx.git, base)
    own = _written(ctx)
    try:
        tree = working_tree(ctx.git, own)
        new = count_cases(ctx.git, tree)
    except RuntimeError as e:
        return [f"test cases not counted: {e}"]
    grown = added_cases(outside_folder(old, plan_rel(ctx)), outside_folder(new, plan_rel(ctx)))
    if not grown:
        return []
    defined = _defined_since(ctx, base, tree)
    # a local definition may override an inherited test that base already collected, so defined alone does not tell
    foreign = {t: now - was for t, (was, now) in grown.items() if was or t not in defined}
    start, phase = phase_record(ctx)["start_commit"], os.path.relpath(ctx.pdir, ctx.top)
    charged = gated("count the phase's test cases", open_charges, ctx.git, start, phase, own)
    lines = [case_refusal("a test that existed or that the writer did not define", 0, foreign),
             case_refusal(phase, phase_limit(ctx.settings), outside_folder(charged, plan_rel(ctx)))]
    return [line for line in lines if line]


def _defined_since(ctx, base, tree):
    """The selectors of the tests that tree, a git tree of the working files, defines and base does not."""
    paths = [p for p in ctx.git.changed_since(base) if is_test(p) and p.endswith((".py", ".go"))]
    return added_tests({p: (ctx.git.show(base, p) or "", ctx.git.show(tree, p) or "") for p in paths})


def _kept(ctx, pair, rejected, what):
    """Return the commit or None. Restore the edits if the call was rejected."""
    if rejected:
        say(f"tests: the writer's call is undone: {rejected}")
        restore(ctx)
        return None
    paths = _written(ctx)  # read before the suite runs, so nothing it writes is committed
    if not paths:
        return None
    pending_suite(ctx)  # a failure does not stop the commit: a new test may expose a bug
    tree = gated("snapshot the writer's files", working_tree, ctx.git, paths)
    listed = gated("compare the writer's files", ctx.git.output, "diff", "--name-only", "--no-renames", "-z",
                   "HEAD", tree, "--")
    remaining = set(listed.split("\0"))
    paths = [path for path in paths if path in remaining]
    if not paths:
        return None
    trailers = [f"Model: {pair['model']}", f"Effort: {pair['effort']}"]
    return gated("commit tests", ctx.gate.commit_tests, paths, trailers, what)


def _record(tried, pair, kept):
    report = {} if kept["rejected"] else tried[-1]["report"]
    return {"model": pair["model"], "effort": pair["effort"], "calls": len(tried), "tokens": _total(tried, "tokens"),
            "cost": _total(tried, "cost"), "seconds": sum(x["seconds"] for x in tried),
            "covered": [x["outcome"] for x in report.get("covered", [])], "skipped": report.get("skipped", []),
            "conventions": len(report.get("conventions", [])), "failing": [x["test"] for x in report.get("failing", [])],
            **kept}


def _written(ctx):
    """Leaves out the plan folder, the caches and the paths changed before the phase began."""
    return scope(changed(ctx), {"files": []}, False, [], plan_rel(ctx))[0]


def _total(tried, key):
    """None when one is unknown."""
    values = [x[key] for x in tried]
    return sum(values) if all(isinstance(v, (int, float)) for v in values) else None


def refresh_test_findings(ctx, record):
    """A review suite can curate tests after the test step, before findings get their permanent indices."""
    tests = record.get("tests") or {}
    writer = tests.get("writer")
    if not writer or writer.get("rejected") or not accepted_removals(record):
        return
    if any(entry["pass"] == "tests" for entry in record.get("findings", [])):
        return
    if _reviewable(ctx, writer)[1]:
        _run(ctx, writer, (tests.get("reviewer") or {}).get("removed", []))


def _run(ctx, writer, removed):
    """Return failing new tests in report order and write review-tests.json."""
    accepted = writer and not writer.get("rejected")
    reported = writer_report(ctx, writer)[1]["tests"] if accepted else []
    curated = accepted_removals(phase_record(ctx))
    tests = [t for t in reported if t["test"] not in removed and not matches_removal(t["test"], curated)]
    command = ctx.settings.get("test_command")
    failed = _failing(ctx, command, [t["test"] for t in tests]) if command and tests else []
    owner = file_owners(read_stages(ctx))
    linted = [_lint_finding(x, owner) for x in _lint(ctx, writer)]
    findings = [*[_finding(t, owner) for t in tests if t["test"] in failed], *linted]
    write_review(os.path.join(ctx.pdir, NAMES[("tests", 1)]),
                 {"findings": findings, "verdict": "not-ready" if findings else "ready"})
    return failed


def _failing(ctx, command, ids):
    """Halts when the command fails and its output names none of ids."""
    say(f"tests: running {len(ids)} new tests")
    ran = ctx.runner.run(["sh", "-c", " ".join([command, *map(shlex.quote, ids)])], ctx.top)
    output = ran.out + ran.err
    failed = [t for t in ids if re.search(re.escape(t) + r"(?!\w)", output)] if ran.code else []
    if ran.code and not failed:
        end = "\n".join(output.splitlines()[-20:])
        raise Halt("build-error", f"the test command failed, exit {ran.code}, naming no new test:\n{end}")
    say(f"tests: {len(failed)} of {len(ids)} new tests fail")
    return failed


def _finding(test, owner):
    matches = [DECIDES.match(part.get("decides", "")) for part in test.get("parts", [])]
    places = [m for m in matches if m and not is_test(m[1])]
    file, line = (places[0][1], int(places[0][2])) if places else ("", 0)
    return {"type": "test", "severity": "blocking" if places else "should-fix", "stage": owner.get(file, "phase"),
            "file": file, "line": line, "evidence": f"the new test {test['test']} fails on the code as it is",
            "action": "fix" if places else "note", "fix_paths": [file] if places else [], "removes": []}


def _lint_finding(lint, owner):
    level = lint["level"]
    return {"type": "structure", "kind": "lint", "level": level,
            "severity": "blocking" if level == "high" else "should-fix", "stage": owner.get(lint["file"], "phase"),
            "file": lint["file"], "line": lint["line"], "evidence": _report_line(lint),
            "action": table_action(lint), "fix_paths": [lint["file"]], "removes": []}
