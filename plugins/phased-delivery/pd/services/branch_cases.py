"""The surviving new test cases of a branch or a phase, charged to the commits that added them."""

import functools
import posixpath
import re
from typing import NamedTuple

from pd.effects.snapshots import working_tree
from pd.effects.system import Git
from pd.rules.case_limit import added_cases
from pd.services.case_count import count_cases

# NUL-ended fields: the commit, its parents and the values of its Plan and Phase trailers
FIELDS = "%H%x00%P%x00%(trailers:key=Plan,valueonly)%x00%(trailers:key=Phase,valueonly)"


class _Commit(NamedTuple):
    rev: str  # the commit, or the tree of uncommitted files
    line: str  # the commit whose merge base with the target is rev's
    parents: list[str]
    phase: str


class _Charge(NamedTuple):
    place: int  # the adding commit's, in parent-to-child order
    row: str


# each charge of a test to whether it still holds its row id: an id that went and came back is a new row
_Held = dict[_Charge, bool]


class _Change(NamedTuple):
    """One test as a commit leaves it."""

    place: int
    rows: list[str]
    before: set[str]  # the parents' row ids
    base: set[str]  # the merge base's row ids


def phase_charges(git: Git, base: str, tip: str) -> dict[str, dict[str, int]]:
    """Each commit's phase folder, `""` for none, to {selector: surviving new cases} from base to tip. A phase without
    surviving cases keeps its key. Raises RuntimeError on count failure."""
    history = _History(git, base)
    head = git.output("rev-parse", "--verify", f"{tip}^{{commit}}").strip()
    return history.by_phase(history.commits(head))


def open_charges(git: Git, start: str, phase: str, paths: list[str]) -> dict[str, int]:
    """The phase's surviving new cases by selector since start, the uncommitted paths counted as its own. Raises
    RuntimeError on failure."""
    history = _History(git, start)
    head = git.head()
    commits = history.commits(head)
    tree = working_tree(git, paths)
    if tree != git.output("rev-parse", f"{head}^{{tree}}").strip():
        commits.append(_Commit(tree, head, [head], phase))
    return history.by_phase(commits).get(phase, {})


class _History:
    """The commits since base, a commit of the target or the empty tree; each commit or tree is counted once."""

    def __init__(self, git: Git, base: str):
        self.git = git
        self.base = base
        self.empty = base == git.output("hash-object", "-t", "tree", "--stdin", stdin="").strip()
        self.count = functools.cache(functools.partial(count_cases, git))

    def commits(self, tip: str) -> list[_Commit]:
        """The commits of tip that base lacks, each after its parents, so tip last."""
        span = tip if self.empty else f"{self.base}..{tip}"
        out = self.git.output("log", "-z", "--reverse", "--topo-order", "--no-show-signature", f"--format={FIELDS}",
                              span, "--")
        fields = out.split("\0")
        records = [fields[i:i + 4] for i in range(0, len(fields) - 1, 4)]
        return [_Commit(sha, sha, parents.split(), _phase_folder(plan or phase))
                for sha, parents, plan, phase in records]

    def by_phase(self, commits: list[_Commit]) -> dict[str, dict[str, int]]:
        """Each phase of commits to its surviving cases at the last of them."""
        grouped: dict[str, dict[str, int]] = {commit.phase: {} for commit in commits}
        if not commits:
            return grouped
        excess = added_cases(self._base_cases(commits[-1]), self.count(commits[-1].rev))
        total = {sel: now - was for sel, (was, now) in excess.items()}
        if not (total and any(grouped)):  # nothing to attribute, so the commits in between stay uncounted
            return {**grouped, "": total} if total else grouped
        walked: dict[str, dict[str, _Held]] = {}
        for place, commit in enumerate(commits):
            walked[commit.rev] = self._charged(commit, place, walked)
        for sel, charges in walked[commits[-1].rev].items():
            for charge in charges:
                cases = grouped[commits[charge.place].phase]
                cases[sel] = cases.get(sel, 0) + 1
        return grouped

    def _base_cases(self, commit: _Commit) -> dict[str, list[str]]:
        base = self.base if self.empty else self.git.output("merge-base", self.base, commit.line).strip()
        return self.count(base)

    def _charged(self, commit: _Commit, place: int, walked: dict) -> dict[str, _Held]:
        """The charges by selector after commit: as many for a test as its cases exceed those at the merge base."""
        cases, base_cases = self.count(commit.rev), self._base_cases(commit)
        held, before = self._inherited(commit, walked)
        base = _rows_as(base_cases, cases)
        excess = added_cases(base_cases, cases)
        charged = {}
        for sel in held.keys() | excess.keys():
            was, now = excess.get(sel, (0, 0))
            change = _Change(place, cases.get(sel, []), before.get(sel, set()), base.get(sel, set()))
            charged[sel] = _settled(held.get(sel, {}), now - was, change)
        return charged

    def _inherited(self, commit: _Commit, walked: dict) -> tuple[dict, dict]:
        """The parents' charges, each once, and their row ids, both by the selectors commit has."""
        cases = self.count(commit.rev)
        held: dict[str, _Held] = {}
        before: dict[str, set[str]] = {}
        for parent in commit.parents:
            old = self.count(parent)
            moved = _moved(old, cases)
            for sel, rows in _rows_as(old, cases).items():
                before.setdefault(sel, set()).update(rows)
            for sel, charges in walked.get(parent, {}).items():
                kept = held.setdefault(moved.get(sel, sel), {})
                for charge, holds in charges.items():
                    kept[charge] = holds or kept.get(charge, False)
        return held, before


def _phase_folder(value: str) -> str:
    """The first trailer value when it is a repository-relative phase folder, `NN-name` last, else empty."""
    path = next(iter(value.splitlines()), "").strip()
    relative = path == posixpath.normpath(path) and not posixpath.isabs(path) and path.split("/")[0] != ".."
    return path if relative and re.fullmatch(r"\d\d-.+", posixpath.basename(path)) else ""


def _moved(old: dict[str, list[str]], new: dict[str, list[str]]) -> dict[str, str]:
    """Old selector to new one for each test that added_cases takes for moved between old and new."""
    gone = {sel: [""] for sel in old.keys() - new.keys()}
    come = {sel: ["", ""] for sel in new.keys() - old.keys()}
    named = {sel.partition("::")[2]: sel for sel in gone}
    # a count before of 1 marks a move, and then only one gone selector has the name
    return {named[sel.partition("::")[2]]: sel for sel, (was, _) in added_cases(gone, come).items() if was}


def _rows_as(old: dict[str, list[str]], new: dict[str, list[str]]) -> dict[str, set[str]]:
    """old's row ids by the selectors new has for its tests."""
    moved = _moved(old, new)
    return {moved.get(sel, sel): set(rows) for sel, rows in old.items()}


def _settled(held: _Held, excess: int, change: _Change) -> _Held:
    """held brought to excess charges. Released first: those whose row id the commit removed, then those whose row id
    was gone already, then the latest added. Added: for row ids the parents lack, those the base lacks too first."""
    holding = {charge for charge, holds in held.items() if holds and charge.row in change.rows}
    if excess < len(held):
        latest = sorted(held, reverse=True)
        ordered = sorted(latest, key=lambda c: (c in holding, not held[c]))
        return {charge: charge in holding for charge in ordered[len(held) - excess:]}
    taken = {charge.row for charge in holding}
    free = sorted((row for row in change.rows if row not in taken),
                  key=lambda row: (row in change.before, row in change.base))
    added = {_Charge(change.place, row): True for row in free[:excess - len(held)]}
    return {**{charge: charge in holding for charge in held}, **added}
