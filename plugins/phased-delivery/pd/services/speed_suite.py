import ast
import os
import shlex
import shutil
import stat
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from pd.data.files import load_json, save_json
from pd.data.plan import is_test
from pd.effects.baseline import Baseline, tree_state
from pd.effects.snapshots import pending_worktree, working_tree
from pd.effects.system import Git, Runner
from pd.measure.named_tests import altered_test_files
from pd.measure.python_items import defs
from pd.rules.driver import stop_why
from pd.rules.gate import scope
from pd.rules.phase_tests import drop_test
from pd.services.calls import call, record_charged, route
from pd.services.case_count import collected_tests, matches_removal, suite_results
from pd.services.curate_tests import curate, replace_curated_file
from pd.services.run_context import (MODELS_TABLE, SUITE_LIMIT, Halt, claim, gated, guarded, mark_left, phase_number,
                                     phase_record, plan_rel, run_suite, suite_result, utc)

KIND = "suite-speeder"


class _Unverified(ValueError):
    pass


@dataclass
class _Attempt:
    baseline: Baseline
    pending: set[str]
    entry: dict


class _PublicationRunner(Runner):
    def __init__(self, runner):
        super().__init__(runner.clock)
        self.runner = runner

    def run(self, cmd, cwd, env=None, stdin=None, timeout=None):
        return self.runner.run(["git", "-c", "core.fsmonitor=false", *cmd[1:]], cwd, env, stdin, timeout)


def speed_up(ctx) -> tuple[dict, list[str]] | None:
    entry = {"started": utc(ctx.clock.now()), "result": "failed", "why": None, "commit": None,
             "options": [], "files": [], "removed": [], "unapplied": [], "folder": None}
    attempt = None
    try:
        claim(ctx)
        pending = _project_paths(ctx, ctx.git.changed_paths())
        attempt = _Attempt(guarded(Baseline, ctx.git, ctx.plan_dir, [ctx.work]), set(pending), entry)
        result = _speed_up(ctx, attempt)
        _accept(ctx, attempt)
        return result
    except Exception as error:
        if isinstance(error, Halt) and error.final:
            raise
        if attempt is not None:
            _rollback(ctx, attempt)
        failed = {**entry, "result": "failed", "why": str(error) or type(error).__name__, "commit": None,
                  "options": [], "files": [], "removed": []}
        _save_entry(ctx, failed)
        return None
    finally:
        if attempt is not None:
            attempt.baseline.close()


def _speed_up(ctx, attempt):
    suite = ctx.settings["suite"]
    collected = _collect(ctx, suite, attempt.entry)
    if collected is not None:
        return _verified_speed_up(ctx, attempt, collected)
    _curate(ctx, attempt)
    result = _trial(ctx, suite)
    if result[0]["exit"] or result[0].get("timed_out"):
        raise ValueError(suite_result(*result))
    return result


def _collect(ctx, suite, entry):
    try:
        with _undo_writes(ctx):
            collected = collected_tests(ctx.runner, ctx.top, suite)
    except RuntimeError as error:
        why = str(error)
    else:
        if collected is not None:
            return collected
        why = "suite is outside the supported single pytest commands"
    _unapplied(entry, KIND, f"changes could not be verified: {why}")
    return None


def _verified_speed_up(ctx, attempt, collected):
    entry = attempt.entry
    _speeder(ctx, attempt, working_tree(ctx.git))
    try:
        result = _checked_trial(ctx, attempt, collected)
    except _Unverified as error:
        paths = _project_paths(ctx, guarded(attempt.baseline.changed))
        for change in [*paths, *entry["options"]] or [KIND]:
            _unapplied(entry, change, str(error))
        _restore_project(ctx, attempt)
        entry["options"] = []
    else:
        if not result[0].get("timed_out"):
            return result
    _curate(ctx, attempt)
    result = _checked_trial(ctx, attempt, collected)
    if result[0].get("timed_out"):
        raise ValueError(suite_result(*result))
    return result


def _speeder(ctx, attempt, tree):
    pair = route(ctx, KIND, {}, {"work": phase_number(ctx)})
    ask = {"label": KIND, "kind": KIND, "sid": None, "extra": [], "keep_briefs": False, "what": KIND, "flags": {}}
    res = call(ctx, ask, pair)
    entry, report = attempt.entry, res["report"]
    for path in res["protected"]:
        _unapplied(entry, path, "the call restored this protected path")
    record_charged(ctx, KIND, res["pair"], res, {})
    if res["exit"]:
        raise ValueError(f"{KIND} exited {res['exit']}: {res['stderr']}")
    if stopped := stop_why(report):
        raise ValueError(stopped)
    _restore_disallowed(ctx, attempt, tree)
    entry["options"] = [f"--{option}={report[key]}" for key, option in (("workers", "numprocesses"), ("dist", "dist"))
                        if report[key] is not None]


def _restore_disallowed(ctx, attempt, tree):
    baseline = attempt.baseline
    users = _user_paths(ctx)
    paths = set(_project_paths(ctx, guarded(baseline.changed))) - users
    rejected = altered_test_files(ctx.top, tree, sorted(paths))
    accepted = paths - {item["file"] for item in rejected}
    guarded(baseline.restore, sorted(paths - accepted))
    _restore_revealed(ctx, attempt, paths | users)
    with _baseline(ctx) as after:
        staged = {p for p in accepted if baseline.index.get(p) != after.index.get(p)}
        denied = _mode_edits(baseline, after, sorted(accepted))
    accepted -= {item["file"] for item in denied}
    denied.extend(_mismatched_sources(ctx, attempt, (tree, sorted(accepted))))
    for item in [*rejected, *denied]:
        _unapplied(attempt.entry, item["file"], item["why"])
    guarded(baseline.restore, [item["file"] for item in denied])
    _unstage(ctx, attempt, sorted(staged - {item["file"] for item in denied}))
    mark_left(ctx)


def _restore_revealed(ctx, attempt, inspected):
    baseline = attempt.baseline
    while paths := [p for p in _project_paths(ctx, guarded(baseline.changed)) if p not in inspected]:
        for path in paths:
            _unapplied(attempt.entry, path, "restoring the agent's edits revealed an unverified path")
        guarded(baseline.restore, paths)


def _mode_edits(before, after, paths):
    executable = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
    return [{"file": p, "why": "the executable mode changed"} for p in paths
            if (before.modes.get(p, 0) ^ after.modes.get(p, 0)) & executable]


def _unstage(ctx, attempt, paths):
    for path in paths:
        source = Path(ctx.top, path)
        content = source.read_bytes()
        guarded(attempt.baseline.restore, [path])
        source.write_bytes(content)
        _unapplied(attempt.entry, f"staged change to {path}", "the speed-up cannot stage changes")


def _mismatched_sources(ctx, attempt, sources):
    tree, paths = sources
    if not paths:
        return []
    with _undo_writes(ctx):
        guarded(attempt.baseline.restore, paths)
        return [{"file": path, "why": "the Git snapshot differs from the original test source"} for path in paths
                if not _same_source(ctx.git, tree, Path(ctx.top, path))]


def _same_source(git, tree, path):
    snapshot = git.output("rev-parse", f"{tree}:{path.relative_to(git.top)}").strip()
    return snapshot == _source_hash(git, path)


def _source_hash(git, path):
    return git.output("hash-object", "--no-filters", "--", str(path)).strip()


def _checked_trial(ctx, attempt, collected):
    expected = {key: test for key, test in collected.items() if not matches_removal(test, attempt.entry["removed"])}
    with tempfile.TemporaryDirectory(prefix="suite-results-", dir=ctx.work) as folder:
        result_path = os.path.join(folder, "suite.xml")
        result = _trial(ctx, f"{_command(ctx, attempt.entry['options'])} --junitxml={shlex.quote(result_path)}")
        if result[0].get("timed_out"):
            return result
        actual = _read_results(result_path)
        if actual.keys() != expected.keys():
            missing, extra = sorted(expected.keys() - actual.keys()), sorted(actual.keys() - expected.keys())
            raise _Unverified(f"pytest results disagree with collection (missing {missing}, unexpected {extra})")
        if nonpassing := [(expected[key], status) for key, status in actual.items() if status != "passed"]:
            _confirm_statuses(ctx, attempt, (folder, nonpassing))
        return result


def _read_results(path):
    try:
        return suite_results(path)
    except ValueError as error:
        raise _Unverified(str(error)) from error


def _confirm_statuses(ctx, attempt, verification):
    folder, nonpassing = verification
    if _user_paths(ctx).intersection(guarded(attempt.baseline.changed)):
        raise _Unverified("test_command could not check the original files after new user edits")
    with _undo_writes(ctx):
        _restore_project(ctx, attempt)
        for index, test in enumerate(nonpassing):
            _confirm_status(ctx, Path(folder, f"individual-{index}.xml"), test)


def _confirm_status(ctx, result, test):
    selector, status = test
    command = ctx.settings.get("test_command")
    if not command:
        raise _Unverified(f"test_command is needed to verify {status} for {selector}")
    selected = f"{command} {shlex.quote(selector)}"
    try:
        with _undo_writes(ctx):
            identities = collected_tests(ctx.runner, ctx.top, selected) or {}
        if list(identities.values()) == [selector]:
            shell = f"{selected} --junitxml={shlex.quote(str(result))}"
            with _undo_writes(ctx):
                run = ctx.runner.run(["sh", "-c", shell], ctx.top, timeout=SUITE_LIMIT)
            if run.code in (0, 1) and _read_results(str(result)) == dict.fromkeys(identities, status):
                return
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        raise _Unverified(f"test_command could not confirm {status} for {selector}: {error}") from error
    raise _Unverified(f"test_command could not confirm {status} for {selector}")


def _curate(ctx, attempt):
    claim(ctx)
    entry = attempt.entry
    with pending_worktree(ctx.git) as checkout:
        detached = Git(checkout, ctx.runner)
        originals = {path: source.read_bytes() for path in detached.tracked()
                     if is_test(path) and (source := Path(checkout, path)).resolve() == source and source.is_file()}
        folder = tempfile.mkdtemp(prefix="suite-curator-", dir=ctx.work)
        entry["folder"] = os.path.relpath(folder, ctx.plan_dir)
        result = _judge(ctx, checkout, folder)
        for item in [*result.refused, *result.not_judged]:
            _unapplied(entry, item.name, item.why)
        if result.not_judged:
            reasons = ", ".join(f"{item.name}: {item.why}" for item in result.not_judged)
            raise ValueError(f"curator judgment incomplete: {reasons}")
        guarded(attempt.baseline.changed)
        _copy_removals(ctx, detached, (result, entry, originals))
    mark_left(ctx)


def _judge(ctx, checkout, folder):
    available = os.path.join(ctx.plan_dir, "models-available.json")
    table = ctx.args.table or MODELS_TABLE
    tempdir, final = tempfile.tempdir, False
    try:
        tempfile.tempdir = os.path.abspath(folder)
        return curate(checkout, [], (available, table), phase=phase_number(ctx))
    except Halt as halt:
        final = halt.final
        raise
    finally:
        tempfile.tempdir = tempdir
        if not final:
            claim(ctx)


def _copy_removals(ctx, detached, curation):
    result, entry, originals = curation
    users = _user_paths(ctx)
    removed = {item.name: item.name.partition("::")[0] for item in result.removed}
    paths = set(removed.values()) - users
    changed = set(detached.changed_paths())
    reasons = dict.fromkeys(paths - changed, "the curator did not change the snapshot file")
    reasons.update(_unapplied_removals(ctx, paths & changed, originals))
    for selector, path in removed.items():
        if path in users or path in reasons:
            _unapplied(entry, selector, reasons.get(path, "the file holds preexisting user edits"))
    kept = [test for test, path in removed.items() if path not in users and path not in reasons]
    entry["removed"] = [_qualified_removal(test, originals[removed[test]]) for test in kept]
    for path in sorted({removed[test] for test in kept}):
        source, target = Path(detached.top, path), Path(ctx.top, path)
        if source.is_file():
            replace_curated_file(str(target), source.read_bytes())
        else:
            target.unlink()


def _qualified_removal(selector, content):
    path, _, name = selector.partition("::")
    if not path.endswith(".py") or not name or "::" in name:
        return selector
    original = content.decode()
    kept = drop_test(path, original, name)
    qualified, = _definitions(original) - _definitions(kept)
    return f"{path}::{qualified.replace('.', '::')}"


def _definitions(source):
    return {name for name, node in defs(ast.parse(source).body, "") if not isinstance(node, ast.ClassDef)}


def _unapplied_removals(ctx, paths, originals):
    return {path: "the curator's snapshot differs from the working file" for path in paths
            if (source := Path(ctx.top, path)).resolve() != source or not source.is_file()
            or source.read_bytes() != originals.get(path)}


def _trial(ctx, command):
    with _undo_writes(ctx):
        result = run_suite(ctx, "edits", command)
    path = _phase_path(ctx)
    phase = load_json(path)
    record = phase["record"]
    _save_document(path, {**phase, "record": {**record, "suite": [*record.get("suite", []), result[0]]}})
    return result


@contextmanager
def _baseline(ctx):
    baseline = guarded(Baseline, ctx.git, ctx.plan_dir, [ctx.work])
    try:
        yield baseline
    finally:
        baseline.close()


@contextmanager
def _undo_writes(ctx):
    with _baseline(ctx) as baseline:
        final = False
        try:
            yield
        except Halt as halt:
            final = halt.final
            raise
        finally:
            if not final:
                guarded(baseline.restore)
                mark_left(ctx)


def _rollback(ctx, attempt):
    branch, original = attempt.baseline.head
    commit = attempt.entry["commit"]
    if commit:
        current_branch, current = ctx.git.head_state()
        if (current_branch, current) == (branch, commit):
            try:
                ctx.git.output("update-ref", "--no-deref", branch or "HEAD", original, current)
            except RuntimeError:
                guarded(attempt.baseline.changed)
                raise
    changed = guarded(attempt.baseline.changed)
    kept = {_phase_path(ctx), os.path.join(ctx.plan_dir, "models-available.json")}
    users = _user_paths(ctx)
    paths = [p for p in changed if p not in users and os.path.normpath(os.path.join(ctx.top, p)) not in kept]
    guarded(attempt.baseline.restore, paths)
    mark_left(ctx)


def _restore_project(ctx, attempt):
    changed = _project_paths(ctx, guarded(attempt.baseline.changed))
    users = _user_paths(ctx)
    guarded(attempt.baseline.restore, [path for path in changed if path not in users])
    mark_left(ctx)


def _accept(ctx, attempt):
    claim(ctx)
    entry = attempt.entry
    files = _project_paths(ctx, guarded(attempt.baseline.changed))
    users = _user_paths(ctx)
    entry["files"] = [path for path in files if path not in users]
    paths = [path for path in entry["files"] if path not in attempt.pending]
    if paths:
        _commit_tests(ctx, attempt, paths)
    suite = _command(ctx, entry["options"])
    if entry["options"]:
        build = os.path.join(ctx.plan_dir, "build.json")
        _save_document(build, {**load_json(build), "suite": suite})
    if not paths:
        mark_left(ctx)
    _save_entry(ctx, {**entry, "result": "accepted"})
    ctx.settings["suite"] = suite


def _commit_tests(ctx, attempt, paths):
    with _baseline(ctx) as verified:
        branch, parent = verified.head
        expected = _verified_entries(verified, paths)
        guarded(attempt.baseline.changed)
        commit = ctx.gate.commit_tests(paths, ctx.settings["trailers"], parent=parent)
        _check_commit(verified, commit, expected)
        if guarded(verified.changed) or _changed_modes(verified):
            raise ValueError("the verified files or index changed before the test commit")
        attempt.entry["commit"] = commit
        ctx.git.output("update-ref", "--no-deref", branch or "HEAD", commit, parent)
        verified.head = branch, commit
        verified.git = Git(ctx.top, _PublicationRunner(ctx.git.runner))
        if guarded(verified.changed) or _changed_modes(verified):
            raise ValueError("publishing the test commit changed the working files or index")
        verified.git.output("-c", f"core.hooksPath={os.devnull}", "--literal-pathspecs", "restore",
                            f"--source={commit}", "--staged", "--ignore-skip-worktree-bits", "--", *paths)
        verified.index = {path: entries for path, entries in (verified.index | expected).items() if entries}
        ctx.left = gated("claim", tree_state, verified.git)
        if guarded(verified.changed) or _changed_modes(verified):
            raise ValueError("restoring the test commit's index changed the verified files or left unexpected entries")


def _verified_entries(verified, paths):
    entries = {}
    for path in paths:
        kind = verified.files[path][0]
        if kind == "absent":
            entries[path] = ()
            continue
        if kind != "file":
            raise ValueError(f"the verified test path is not a regular file: {path}")
        mode = "100755" if verified.modes[path] & stat.S_IXUSR else "100644"
        source = _source_hash(verified.git, Path(verified.top, path))
        entries[path] = (f"{mode} {source} 0",)
    return entries


def _check_commit(verified, commit, expected):
    if verified.git.output("rev-list", "--parents", "-n", "1", commit).split() != [commit, verified.head[1]]:
        raise ValueError("the test commit does not have the verified parent")
    listed = verified.git.output("diff-tree", "--no-commit-id", "--no-renames", "--no-abbrev", "-r", "-z", commit)
    rows = iter(listed.split("\0")[:-1])
    committed = {}
    for info, path in zip(rows, rows, strict=True):
        _, mode, _, source, _ = info.split()
        committed[path] = () if mode == "000000" else (f"{mode} {source} 0",)
    if committed != expected:
        mismatches = sorted(path for path in expected.keys() | committed.keys() if expected.get(path) != committed.get(path))
        raise ValueError(f"the test commit differs from the verified files: {', '.join(mismatches)}")


def _changed_modes(verified):
    return [path for path, mode in verified.modes.items()
            if stat.S_IMODE(Path(verified.top, path).lstat().st_mode) != mode]


def _command(ctx, options):
    return " ".join([ctx.settings["suite"], *options])


def _unapplied(entry, change, why):
    entry["unapplied"].append({"change": change, "why": why})


def _user_paths(ctx):
    return {p.rstrip("/") for p in phase_record(ctx).get("preexisting", [])}


def _project_paths(ctx, paths):
    return scope(paths, {"files": []}, False, [], plan_rel(ctx))[0]


def _phase_path(ctx):
    return os.path.join(ctx.pdir, "phase.json")


def _save_entry(ctx, entry):
    path = _phase_path(ctx)
    phase = load_json(path)
    record = phase["record"]
    _save_document(path, {**phase, "record": {**record, "speed_ups": [*record.get("speed_ups", []), entry]}})


def _save_document(path, document):
    with tempfile.TemporaryDirectory(prefix=".suite-", dir=os.path.dirname(path)) as folder:
        draft = os.path.join(folder, os.path.basename(path))
        save_json(draft, document)
        shutil.copymode(path, draft)
        os.replace(draft, path)
