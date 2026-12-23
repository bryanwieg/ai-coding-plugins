"""The session hook's check of a git commit before Git runs it."""

import glob
import os
import re
import shutil
import signal
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from getopt import GetoptError, getopt, gnu_getopt
from itertools import chain, pairwise
from typing import NamedTuple

from pd.effects.shell import Command, Word, executable_index, parse_commands
from pd.effects.system import Completed, Git, Runner
from pd.rules.case_limit import branch_refusals
from pd.services.branch_cases import phase_charges

DEADLINE = 90  # seconds the whole decision may take; the hook's own timeout must be longer
SETTING = "phased-delivery.base"
ADVICE = "give Git an explicit commit command on its own, its message in -m or -F"
SCRIPTED = ("sh", "bash", "dash", "ksh", "zsh", "eval")  # they run a text among their words
WRAPPERS = ("env", "command", "nohup", "time", "timeout", "exec", "eval", "nice", "sudo", "xargs")
READ_ONLY = ("status", "diff", "log", "show")
ADD_SHORT, ADD_LONG = "AufvN", "all update force verbose intent-to-add"  # git add's options that ask nothing
# the variables that change which repository, files or settings a commit uses
REDIRECTING = re.compile(r"(GIT_(?!AUTHOR_|COMMITTER_|EDITOR=)\w*|HOME|XDG_CONFIG_HOME|PATH)=")
# "$(cat <<'EOF' ... EOF)", the shell's way to give a literal text of several lines
CAT_TEXT = re.compile(r"""(?P<lead>[^$`]*)\$\(\s*cat\s*<<(?P<tabs>-?)[ \t]*(['"])(?P<end>[\w.-]+)\3[ \t]*\n"""
                      r"(?P<body>(?:[^\n]*\n)*?)(?P<last>\t*)(?P=end)\s*\)")

# git's own options and those of git commit, as getopt takes them
GIT_SHORT = "C:c:pPhv"
GIT_LONG = ("paginate no-pager no-optional-locks no-advice help version git-dir= work-tree= namespace= config-env= "
            "super-prefix= attr-source= exec-path=? html-path man-path info-path bare no-replace-objects no-lazy-fetch "
            "literal-pathspecs glob-pathspecs noglob-pathspecs icase-pathspecs")
GIT_PLAIN = {"-C", "-c", "-p", "-P", "--paginate", "--no-pager", "--no-optional-locks", "--no-advice"}
VALUED = ("m", "F", "C", "c", "t", "message", "file", "reuse-message", "reedit-message", "template", "fixup", "squash",
          "author", "date", "cleanup", "trailer", "pathspec-from-file")
SHORT = "aioepvqnszhS::u::" + "".join(f"{name}:" for name in VALUED if len(name) == 1)
LONG = " ".join(f"{name}=" for name in VALUED if len(name) > 1) + (
    " gpg-sign=? untracked-files=? all include only edit no-edit interactive patch verbose no-verbose quiet no-quiet "
    "verify no-verify signoff no-signoff amend no-amend allow-empty allow-empty-message reset-author no-gpg-sign "
    "post-rewrite no-post-rewrite status no-status branch ahead-behind no-ahead-behind pathspec-file-nul dry-run short "
    "porcelain long null help")
NO_COMMIT = {"--dry-run", "--short", "--porcelain", "--long", "-z", "--null", "--help", "-h"}
CHOOSING = {"-p", "--patch", "--interactive"}
# no hook, daemon or cleanup of the repository starts from the decision's git commands
QUIET = ("-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false", "-c", "rerere.enabled=false",
         "-c", "gc.auto=0", "-c", "maintenance.auto=false")


class _QuietRunner(Runner):
    """runner, with QUIET's settings for each git command."""

    def __init__(self, runner: Runner):
        super().__init__(runner.clock)
        self.runner = runner

    def run(self, cmd: list[str], cwd: str, env: dict | None = None, stdin: str | None = None,
            timeout: float | None = None) -> Completed:
        quiet = ["git", *QUIET, *cmd[1:]] if cmd[0] == "git" else cmd
        return self.runner.run(quiet, cwd, env, stdin, timeout)


class _Asked(NamedTuple):
    """A commit, or an add before it, as its command asks for it."""

    folder: str
    env: dict[str, str]  # the variables set for it alone
    args: list[str]  # git's, its signature left out


class _NoTarget(RuntimeError):
    """No branch to compare the commit with: it is let through with a warning, as a new local repository has none."""


def hook_decision(event: dict, git: Git) -> dict | None:
    """The answer to a PreToolUse Bash event, git the repository at its cwd: the denial of a commit over the branch
    allowance or not countable, a warning for one with no branch to compare with, else None."""
    given = event.get("tool_input")
    text = given.get("command") if isinstance(given, dict) else None
    if event.get("tool_name") != "Bash" or not isinstance(text, str):
        return None
    workdir = given.get("workdir")
    folder = os.path.join(event.get("cwd") or git.top, workdir if isinstance(workdir, str) else "")
    found = None  # not known until the command is read
    try:
        with _deadline():
            commands = parse_commands(text, folder)
            found = [at for at, command in enumerate(commands) if _commits(command.words)]
            lines = _refusals(commands[:found[-1] + 1], git) if found else []
    except _NoTarget as error:
        return {"systemMessage": f"test cases not counted: {error}"}
    except Exception as error:  # noqa: BLE001 -- an error that left the hook would let the commit run
        # a command that cannot be read is taken to commit when it says so
        lines = [f"test cases not counted: {error}"] if found or "commit" in text else []
    return _denial("\n".join(lines)) if lines else None


def _denial(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


@contextmanager
def _deadline() -> Iterator[None]:
    """Raises RuntimeError in the body once DEADLINE seconds have passed."""
    # an alarm, as a time limit on each command would not reach the Go counter's own
    def expire(*_):
        raise RuntimeError(f"not finished within {DEADLINE} seconds")

    before = signal.signal(signal.SIGALRM, expire)
    signal.setitimer(signal.ITIMER_REAL, DEADLINE)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def _unclear(why: str) -> ValueError:
    return ValueError(f"{why}; {ADVICE}")


def _run(words: list[Word]) -> list[Word]:
    """The words from the program's name on."""
    return words[executable_index(words):]


def _program(words: list[Word]) -> str:
    """The name of the program a command runs, empty without one."""
    return "".join(os.path.basename(w.text) for w in _run(words)[:1])


def _commits(words: list[Word]) -> bool:
    """Whether a command makes a commit itself, through a wrapper or in a script or substitution among its words."""
    run = _run(words)
    name = _program(run)
    if name == "git" and _makes_commit(run):
        return True
    if name in WRAPPERS and any(_commits(run[at:]) for at in range(1, len(run))):
        return True
    scripts = [w.text for w in run[1:]] if name in SCRIPTED else []
    for word in words:
        scripts += [] if word.known else _substituted(word.text)
    inner = chain.from_iterable(parse_commands(script, os.sep) for script in scripts)
    return any(_commits(command.words) for command in inner)


def _substituted(text: str) -> list[str]:
    """The scripts the substitutions in text run, the last one with what follows it."""
    opened = re.search(r"\$\(|`", text)
    if opened is None:
        return []
    rest = text[opened.end():]
    if opened[0] == "$(":  # its end is left to the parser, which knows a here-document's text from commands
        return [rest]
    script, _, after = rest.partition("`")
    return [script, *_substituted(after)]


def _git_parts(texts: list[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """The options before git's subcommand, and the subcommand with its arguments."""
    try:
        return getopt(texts[1:], GIT_SHORT, GIT_LONG.split())
    except GetoptError as error:
        raise _unclear(f"git: {error}") from error


def _makes_commit(words: list[Word]) -> bool:
    # an unknown word is no flag: what the shell makes of it may not stop a commit
    written = [w.text for w in words]
    texts = [w.text if w.known else "\0" for w in words]
    try:
        options, rest = _git_parts(texts)
    except ValueError:
        return "commit" in written
    if {"-h", "--help", "-v", "--version"} & {key for key, _ in options}:
        return False
    if rest[:1] != ["commit"]:
        # unknown options may stand before the subcommand
        return rest[:1] == ["\0"] and "commit" in written[-len(rest):]
    try:
        return not NO_COMMIT & {key for key, _ in gnu_getopt(rest[1:], SHORT, LONG.split())[0]}
    except GetoptError:
        return True  # its options are judged when the candidate is built


def _refusals(commands: list[Command], git: Git) -> list[str]:
    """The allowance lines the commit that ends commands would break."""
    *before, commit = commands
    adds = [c for c in before if _adds(c)]
    if not all(_harmless(c) for c in before if c not in adds):
        raise _unclear("a command before the commit may change what it holds")
    joins = {c.before for c in commands[1:]}
    if any(_program(c.words) == "cd" for c in before) and {"|", "&"} & joins:
        raise _unclear("the commit's folder is not known")
    if adds and joins - {"&&", ";"} or _may_skip(commands):
        raise _unclear("whether git add or cd is done before the commit is not known")
    asked = _asked(commit)
    runner = _QuietRunner(git.runner)
    top = Git(asked.folder, runner).toplevel()
    if top is None:
        raise RuntimeError(f"{asked.folder} is in no git repository")
    repo = Git(top, runner)
    staged = [*map(_asked, adds)]
    if any(Git(add.folder, runner).toplevel() != top for add in staged):
        raise _unclear("git add before the commit is for another repository")
    base, tip = _target(repo), _candidate(repo, asked, staged)
    # a first commit is compared with the empty tree, which has no history
    if repo.head_state()[1] and repo.runner.run(["git", "-C", top, "merge-base", base, tip], top).code:
        raise RuntimeError(f"the commit has no history in common with {base}; set git config {SETTING} to one that has")
    return branch_refusals(phase_charges(repo, base, tip))


def _may_skip(commands: list[Command]) -> bool:
    """Whether the commit may be made with a git add or cd skipped, as after a git diff that failed."""
    for at, (one, after) in enumerate(pairwise(commands), 1):
        reads = not _adds(one) and _program(one.words) != "cd"  # a failing add or cd fails the preview too
        if reads and after.before in ("&&", "||") and any(_adds(c) or _program(c.words) == "cd" for c in commands[at:]):
            # a group's end is not told, so only && up to the commit skips the commit as well
            return {c.before for c in commands[at:]} != {"&&"}
    return False


def _harmless(command: Command) -> bool:
    """Whether command, run before a commit, leaves the commit as it is."""
    run = [w.text for w in _run(command.words)]
    if command.writes or not run or not all(w.known for w in command.words):
        return False
    if run[0] == "cd":
        return True
    rest = _git_parts(run)[1] if _program(command.words) == "git" else []
    return bool(rest) and rest[0] in READ_ONLY and not any(text.startswith("--output") for text in rest)


def _adds(command: Command) -> bool:
    """Whether command is a git add whose effect on the index can be replayed."""
    # words before git, as `!` or `then`, would make its run depend on more than the join
    return (not command.writes and _program(command.words) == "git" and _run(command.words) == command.words
            and _git_parts([w.text for w in command.words])[1][:1] == ["add"])


def _asked(command: Command) -> _Asked:
    """What the commit or add command asks of git, every word of it settled."""
    run = _run(command.words)
    lead = [_literal(w) for w in command.words[:len(command.words) - len(run)]]
    if _program(run) != "git":
        raise _unclear("the commit runs through another command")
    if any(map(REDIRECTING.match, lead)):
        raise _unclear("a variable set for the commit changes what it uses")
    options, rest = _git_parts([_literal(w) for w in run])
    odd = {key for key, _ in options} - GIT_PLAIN
    if odd:
        raise _unclear(f"git {', '.join(sorted(odd))} is not supported")
    if command.folder is None:
        raise _unclear("the commit's folder is not known")
    folder = os.path.join(command.folder, *(value for key, value in options if key == "-C"))
    settings = [*chain.from_iterable(option for option in options if option[0] == "-c")]
    env = dict(text.split("=", 1) for text in lead if "=" in text)
    # QUIET again after the command's own settings, as git takes the last value of each
    args = _add_args(rest[1:]) if rest[0] == "add" else _commit_args(rest[1:])
    return _Asked(folder, env, [*settings, *QUIET, rest[0], *args])


def _literal(word: Word) -> str:
    """The text the shell makes of word when that is known without running or expanding anything."""
    if word.known and not word.glob.startswith("~") and word.glob.replace("[~]", "~") == glob.escape(word.text):
        return word.text
    found = CAT_TEXT.fullmatch(word.text)
    if found is None or (found["last"] and not found["tabs"]):
        raise _unclear(f"the shell decides what {word.text} is")
    lines = found["body"].split("\n")
    if found["tabs"]:
        lines = [line.lstrip("\t") for line in lines]
    if found["end"] in lines:
        raise _unclear(f"the shell decides what {word.text} is")
    return found["lead"] + "\n".join(lines).rstrip("\n")


def _add_args(texts: list[str]) -> list[str]:
    """The arguments of git add, checked."""
    try:
        options, paths = gnu_getopt(texts, ADD_SHORT, ADD_LONG.split())
    except GetoptError as error:
        raise _unclear(f"git add: {error}") from error
    return [*(key for key, _ in options), "--", *paths]


def _commit_args(texts: list[str]) -> list[str]:
    """The arguments of git commit, checked and unsigned."""
    try:
        options, paths = gnu_getopt(texts, SHORT, LONG.split())
    except GetoptError as error:
        raise _unclear(f"git commit: {error}") from error
    if CHOOSING & {key for key, _ in options}:
        raise _unclear("an interactive commit is not known before it is made")
    args = []
    for key, value in options:
        if key in ("-F", "--file", "--pathspec-from-file") and re.match(r"-$|/dev/|/proc/", value):
            raise _unclear("the commit reads its standard input")
        if key.lstrip("-") in VALUED:
            args += [key, value]
        else:
            args.append(f"{key}={value}" if value and key.startswith("--") else key + value)
    return [*args, "--no-gpg-sign", "--", *paths]


def _target(repo: Git) -> str:
    """The commit the branch is compared with, the empty tree before a first commit."""
    branch, head = repo.head_state()
    if not head:
        return repo.output("hash-object", "-t", "tree", "--stdin", stdin="").strip()
    asked = repo.runner.run(["git", "-C", repo.top, "config", "--get", SETTING], repo.top)
    if asked.code not in (0, 1):  # 1: not set
        raise RuntimeError(f"git config {SETTING}: {asked.err.strip()}")
    refs = _default_refs(repo, branch) if asked.code else [asked.out.strip()]
    for ref in refs:
        found = repo.runner.run(["git", "-C", repo.top, "rev-parse", "-q", "--verify", "--end-of-options",
                                 f"{ref}^{{commit}}"], repo.top)
        if found.code == 0:
            return found.out.strip()
    missing = f"no commit to compare with ({', '.join(refs)}); set git config {SETTING} to one"
    raise _NoTarget(missing) if asked.code else RuntimeError(missing)


def _default_refs(repo: Git, branch: str) -> list[str]:
    """The refs that may stand for the target without a setting, the first choice first."""
    remotes = repo.output("remote").split()
    chosen = ["origin"] if "origin" in remotes else remotes
    remote = [f"refs/remotes/{name}/HEAD" for name in chosen if len(chosen) == 1]
    return remote + [ref for ref in ("refs/heads/main", "refs/heads/master") if ref != branch]


def _candidate(repo: Git, asked: _Asked, staged: list[_Asked]) -> str:
    """The commit git makes as asked after the adds in staged, held by no ref of the repository."""
    common = repo.common_dir()
    live = repo.output("rev-parse", "--absolute-git-dir").strip()
    # a git folder as a linked worktree has: its HEAD, index and merge state are its own, the objects are shared
    with tempfile.TemporaryDirectory(prefix="pd-commit-", dir=common) as own:
        for entry in os.scandir(live):
            if entry.is_file() and not entry.name.endswith(".lock"):
                shutil.copy2(entry.path, own)  # with its time, by which git tells a file edited since the index
        _write(os.path.join(own, "commondir"), os.path.realpath(common))
        # refs/worktree is a worktree's own, so a first commit makes no branch either
        _write(os.path.join(own, "HEAD"), repo.head_state()[1] or "ref: refs/worktree/preview")
        env = {**os.environ, **asked.env, "GIT_DIR": own, "GIT_WORK_TREE": repo.top,
               "GIT_INDEX_FILE": os.path.join(own, "index"), "GIT_EDITOR": "false"}
        for step in (*staged, asked):
            made = repo.runner.run(["git", *step.args], step.folder, env, stdin="")
            if made.code:
                raise _unclear(f"git {'commit' if step is asked else 'add'}: {(made.err + made.out).strip()}")
        return repo.runner.run(["git", "rev-parse", "HEAD"], asked.folder, env).out.strip()


def _write(path: str, text: str) -> None:
    with open(path, "w") as file:
        file.write(f"{text}\n")
