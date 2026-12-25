import os
import re
import subprocess
import tempfile
from pathlib import Path

from pd.data.settings import load_settings
from pd.effects.system import Git, Runner
from pd.measure import measure
from pd.rules.case_limit import branch_refusals
from pd.rules.driver import finding_line
from pd.rules.load import is_code
from pd.services.branch_cases import phase_charges

SETTING = "phased-delivery.base"
SETTINGS_FILE = ".phased-delivery/helpers.json"
PATH_KEY_BY_EDIT_TOOL = {"Edit": "file_path", "Write": "file_path", "NotebookEdit": "notebook_path"}
PLAN_METRICS = {"outside_import"}  # judged against a plan's contracts, which direct work lacks


class NoTarget(RuntimeError):
    """No branch to compare the change with, as in a new local repository."""


def target_commit(repo: Git) -> str:
    """The commit the branch is compared with, the empty tree before a first commit."""
    branch, head = repo.head_state()
    if not head:
        return _empty_tree(repo)
    asked = repo.runner.run(["git", "-C", repo.top, "config", "--get", SETTING], repo.top)
    if asked.code not in (0, 1):  # 1: not set
        raise RuntimeError(f"git config {SETTING}: {asked.err.strip()}")
    refs = _default_refs(repo, branch) if asked.code else [asked.out.strip()]
    commit = next(filter(None, (_commit_at(repo, ref) for ref in refs)), None)
    if commit is None:
        missing = f"no commit to compare with ({', '.join(refs)}); set git config {SETTING} to one"
        raise NoTarget(missing) if asked.code else RuntimeError(missing)
    return commit


def _commit_at(repo: Git, ref: str) -> str | None:
    found = repo.runner.run(["git", "-C", repo.top, "rev-parse", "-q", "--verify", "--end-of-options",
                             f"{ref}^{{commit}}"], repo.top)
    return None if found.code else found.out.strip()


def _default_refs(repo: Git, branch: str) -> list[str]:
    """The refs that may stand for the target without a setting, the first choice first."""
    remotes = repo.output("remote").split()
    chosen = ["origin"] if "origin" in remotes else remotes
    remote = [f"refs/remotes/{name}/HEAD" for name in chosen if len(chosen) == 1]
    return remote + [ref for ref in ("refs/heads/main", "refs/heads/master") if ref != branch]


def _empty_tree(repo: Git) -> str:
    return repo.output("hash-object", "-t", "tree", "--stdin", stdin="").strip()


def change_refusals(git: Git, base: str, tip: str) -> tuple[list[str], list[str]]:
    """The lines that refuse the change from base, a commit or the empty tree, to the commit tip, and the files not
    measured, which refuse nothing. Raises RuntimeError, ValueError or OSError when the change cannot be judged."""
    cases = branch_refusals(phase_charges(git, base, tip))
    start = base if base == _empty_tree(git) else git.output("merge-base", base, tip).strip()
    with git.worktree(tip) as top:
        checkout = Git(top, git.runner)
        # the worktree has the caller's sparse checkout, and read-tree keeps what an index already leaves out
        checkout.output("read-tree", "--empty")
        checkout.output("read-tree", "--reset", "-u", "--no-sparse-checkout", "--no-recurse-submodules", tip)
        result = _measured(checkout, start, checkout.changed_with_rename_sources(start))
    return cases + _high_lines(result["findings"]), result["not_measured"]


def mark_prompt(event: dict) -> None:
    """Record that the session's turn starts now. Raises ValueError on an unusable session_id."""
    _set_marker(_marker(event, "prompt"))


def edit_answer(event: dict, git: Git) -> dict | None:
    """The answer to a PostToolUse event, git the repository at its cwd: the high findings in the files changed since
    the session's last prompt or edit check."""
    work = _work(_edited_folder(event, git), git.runner)
    if work is None:
        return None
    repo, base = work
    marker = _marker(event, "edit")
    since = _latest(marker, _marker(event, "prompt"))
    _set_marker(marker)  # before looking, so that a file changed meanwhile is looked at again next time
    paths = repo.changed_with_rename_sources(base)
    touched = _touched(repo, paths, since)
    if not touched:
        return None
    # measured with the whole change, as a function may have moved here from another file of it
    lines = _high_lines(_within(_measured(repo, base, paths)["findings"], touched))
    if not lines:
        return None
    text = "\n".join(["High findings in the files just changed; fix them before going on:", *lines])
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}


def stop_answer(event: dict, git: Git) -> dict | None:
    """The answer to a Stop event, git the repository at its cwd: the turn is sent back once for the high findings of
    the whole change, else the user is told of what is left."""
    work = _work(git.top, git.runner)
    if work is None:
        return None
    repo, base = work
    paths = repo.changed_with_rename_sources(base)
    result = _measured(repo, base, paths)
    high = _high_lines(result["findings"])
    if high and not event.get("stop_hook_active"):
        return {"decision": "block", "reason": "\n".join(["The change holds high findings; fix them:", *high])}
    turn = _touched(repo, paths, _latest(_marker(event, "prompt")))
    left = ["High findings left in the change:", *high] if high else []
    report = left + (_turn_lines(result, turn, paths) + [_new_files_line(repo, base, paths)] if turn else [])
    return {"systemMessage": "\n".join(report)} if report else None


def _turn_lines(result: dict, turn: set[str], paths: list[str]) -> list[str]:
    lower = [finding_line(f) for f in _within(result["findings"], turn)
             if f["level"] != "high" and f["metric"] not in PLAN_METRICS]
    unmeasured = [f"  - {entry}" for entry in result["not_measured"] if _entry_path(entry, paths) in turn]
    return ((["Medium and low findings in the files of this turn:", *lower] if lower else [])
            + (["Files of this turn not measured:", *unmeasured] if unmeasured else []))


def _entry_path(entry: str, paths: list[str]) -> str:
    """The path of a not_measured entry, which is one of paths alone or followed by `: ` and a reason."""
    # the longest, as a path may itself hold ": "
    return max((p for p in paths if f"{entry}: ".startswith(f"{p}: ")), key=len)


def _new_files_line(repo: Git, base: str, paths: list[str]) -> str:
    at_base = set(repo.output("ls-tree", "-r", "-z", "--name-only", base).split("\0"))
    # an untracked nested repository is listed as its folder
    new = [p for p in paths if is_code(p) and p not in at_base and os.path.isfile(os.path.join(repo.top, p))]
    return f"New code files in the whole change: {len(new)}"


def _edited_folder(event: dict, git: Git) -> str:
    """The folder of an edit tool's file, else the event's cwd."""
    given = event.get("tool_input")
    path = given.get(PATH_KEY_BY_EDIT_TOOL.get(event.get("tool_name"))) if isinstance(given, dict) else None
    return os.path.join(git.top, os.path.dirname(path)) if isinstance(path, str) else git.top


def _work(folder: str, runner: Runner) -> tuple[Git, str] | None:
    """The repository holding folder and the commit its change is compared with; None without either."""
    top = Git(folder, runner).toplevel()
    if top is None:
        return None
    repo = Git(top, runner)
    head = repo.head_state()[1]
    if not head:
        return None
    try:
        target = target_commit(repo)
    except NoTarget:
        return repo, head
    return repo, repo.output("merge-base", target, head).strip()


def _measured(repo: Git, base: str, paths: list[str]) -> dict:
    """measure()'s result for the working tree of repo, under the settings base holds."""
    settings = _settings_at(repo, base)
    try:
        return measure(repo.top, base, paths, settings, {"allow": [], "contract_paths": []})
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f"{error} {error.stderr}".strip()) from error
    except (OSError, RuntimeError, ValueError):
        raise
    except Exception as error:
        raise RuntimeError(f"measuring failed: {type(error).__name__}: {error}") from error


def _settings_at(repo: Git, base: str) -> dict:
    held = repo.output("ls-tree", "--name-only", base, "--", SETTINGS_FILE)
    text = repo.output("show", f"{base}:{SETTINGS_FILE}") if held else None
    with tempfile.TemporaryDirectory(prefix="pd-settings-") as folder:
        if text is not None:
            copy = Path(folder, SETTINGS_FILE)
            copy.parent.mkdir()
            copy.write_text(text, encoding="utf-8")
        return load_settings(folder, None)


def _within(findings: list[dict], paths: set[str]) -> list[dict]:
    return [f for f in findings if f["file"] in paths]


def _high_lines(findings: list[dict]) -> list[str]:
    return [finding_line(f) for f in findings if f["level"] == "high"]


def _marker(event: dict, name: str) -> Path:
    """The session's empty file whose modification time is when its last prompt or edit check was."""
    session = event.get("session_id")
    if not isinstance(session, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", session):
        raise ValueError("session_id must be a non-empty string of ASCII letters, digits, - and _")
    return Path(tempfile.gettempdir(), f"pd-{session}-{name}")


def _latest(*markers: Path) -> int:
    """The latest time a marker was set, in nanoseconds; 0 when none was."""
    return max((m.lstat().st_mtime_ns for m in markers if os.path.lexists(m)), default=0)


def _set_marker(marker: Path) -> None:
    # Replace the entry in the shared temp folder without following a link there.
    with tempfile.TemporaryDirectory(dir=marker.parent) as folder:
        fresh = Path(folder, "marker")
        fresh.touch()
        fresh.replace(marker)


def _touched(repo: Git, paths: list[str], since: int) -> set[str]:
    """The paths whose ctime, which a move or a copy that keeps the mtime sets too, is later than since; all for 0."""
    full = {p: os.path.join(repo.top, p) for p in paths}
    return {p for p, at in full.items() if not since or (os.path.lexists(at) and os.lstat(at).st_ctime_ns > since)}
