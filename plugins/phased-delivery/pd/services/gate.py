"""The gate of a phase's stages: the start state, the record of each attempt and run, the checks, rejection,
the stage commit, the premium spend and the phase's finish, as build-check does them."""

import hashlib
import itertools
import json
import os
import sys
import time

from pd.data import files
from pd.data.plan import STAGE_FILE, is_outline, is_test, load_checked, outline_schema, schema
from pd.data.records import add_attempt, add_run, pin_revision, pinned_start, stage_status
from pd.effects.snapshots import working_tree
from pd.render import gate as render
from pd.rules import gate as rules
from pd.rules.case_limit import case_refusal, phase_limit
from pd.rules.load import needs, needs_arg
from pd.rules.stage_checks import problem, revision_problems
from pd.services.branch_cases import open_charges
from pd.services.case_count import count_cases
from pd.services.load import by_driver, dimensions
from pd.services.plan_check import LAYERED, render_plan

RUNS = ("review", "prepare", "revise", "test-writer", "test-reviewer", "moved")  # logged in phase.json for spend only
OPTIONAL_FIELDS = ("started", "seconds", "beyond_pack", "test_runs", "output_tokens", "model_seconds", "feedback",
                   "routed", "session", "split")
TAIL = 20  # output lines kept of a failing check, for the next try
TICK = 60.0  # seconds a check's output may be silent before its reader looks again
REVIEW_FILES = ("review.json", "review-structure.json", "review-r2.json", "review-structure-r2.json",
                "review-tests.json")
PRACTICE_KINDS = {"structure": {"limit", "growth", "split", "dense", "boundary", "pattern", "lint"},
                  "leftover": {"orphan", "unreferenced", "residue"}, "reuse": {"duplicate", "forbidden", "existing"}}


class Refused(ValueError):
    """The phase failed validation: problems, each printed as one JSON line, and the command's exit."""

    def __init__(self, problems: list[dict], code: int):
        super().__init__("\n".join(json.dumps(p) for p in problems))
        self.problems = problems
        self.code = code


class Declined(ValueError):
    """A request the gate turns down, such as a commit with no accepted attempt: one line, the command's exit 1."""

    code = 1


class Gate:
    """The gate of the phase in phase_dir, in the git repository at top: git a pd.effects.system.Git, runner its
    Runner, and measurer the measurer of a stage's change."""

    def __init__(self, top: str, phase_dir: str, git, runner, measurer):
        self.top = top
        self.phase_dir = phase_dir
        self.git = git
        self.runner = runner
        self.measurer = measurer
        self.pdir = os.path.realpath(phase_dir)
        self.plan_dir = os.path.dirname(self.pdir)

    def start(self) -> None:
        """Validate the phase, drop built when a stage is not done, and write HEAD and the paths already changed into
        its record; on resume add the paths changed since."""
        pj, stages, problems = self._checked()
        loadable = all(p["kind"] == "revision" for p in problems)  # render_plan reads every file unchecked
        if pj and "built" in pj["record"] and any(stage_status(s) != "done" for s in stages.values()):
            del pj["record"]["built"]  # before the refusal: a halted run must not show the phase as built
            self._save_phase(pj)
            if loadable:
                render_plan(self.plan_dir)
        if problems:
            raise Refused(problems, 5 if loadable else 1)
        now, rec = self.git.changed_paths(), pj["record"]
        if pinned_start(rec, stages.values()):
            # resume: keep paths changed since the last run, so a restore never deletes or reverts them
            if new := self._outside(now, set(rec["preexisting"]).union(*map(_brief_files, stages.values())))[0]:
                self._save_phase(pj, preexisting=rec["preexisting"] + new)
            return
        name = os.path.basename(self.pdir)
        dirty = []
        for sid, s in stages.items():
            dirty += [{"file": f"{name}/{sid}.json", "where": sid, "msg": f"stage file already modified: {p}"}
                      for p in _brief_files(s) if p in now]
        if dirty:
            raise Refused(dirty, 1)
        self._save_phase(pj, start_commit=self.git.head(), preexisting=now)

    def claim(self, paths: list[str], left: list[str]) -> list[str]:
        """Add the user's paths to preexisting; when any is a file of a stage not done or one of left, only return those."""
        pj, stages, problems = self._checked()
        if pj is None:
            raise Refused(problems, 2)
        new = self._outside(paths, pj["record"]["preexisting"])[0]
        unbuilt = set().union(*(_brief_files(s) for s in stages.values() if stage_status(s) != "done"))
        unclear = [p for p in new if p in unbuilt or p in left]
        if new and not unclear:
            self._save_phase(pj, preexisting=pj["record"]["preexisting"] + new)
        return unclear

    def record(self, args, on_checks) -> dict:
        """Log an attempt, or a review, prepare or revise run, from args (record's options); gate an attempt,
        calling on_checks, when not None, just before its checks run or are reused. The printed line: {stage,
        attempt, result, why (an attempt's only), outside, checks, measured}."""
        a = args
        pj, stages = self._started()
        base = {"n": 0, "fix": a.fix, "tool": a.tool, "model": a.model, "effort": a.effort, "exit": a.exit_code,
                "tokens": a.tokens, "cost": a.cost, "cap": a.cap, "tool_calls": a.tool_calls, "premium": a.premium,
                "why": "", "commit": "", **{k: getattr(a, k) for k in OPTIONAL_FIELDS if getattr(a, k) is not None}}
        if a.stage in RUNS:
            run = {"stage": a.stage, **base, "result": a.stage, "why": a.why or ""}
            self._save_phase(add_run(pj, run))
            return {"stage": a.stage, "attempt": 0, "result": a.stage, "outside": [], "checks": [], "measured": []}
        s = pin_revision(_buildable(stages, a))
        uncommitted = (_brief_files(x) for x in stages.values() if not x["record"].get("commit"))
        allowed = {*_brief_files(s), *pj["record"]["preexisting"]}.union(*uncommitted)
        changed = self.git.changed_paths()
        outside, tests_outside = self._outside(changed, allowed, a.fix, a.fix_tests)
        barred = "" if a.exit_code or outside else rules.barred(
            s["brief"].get("kind"), self._outside(changed, pj["record"]["preexisting"])[0],
            self._refused_cases(a, pj["record"], s["brief"]))
        gated = not a.exit_code and not outside and not barred
        if gated and s["brief"]["checks"] and on_checks:
            on_checks()
        checks, check_fields = self._gate_checks(a, s["brief"]["checks"], gated)
        found = self._measured(pj, s["brief"]) if gated else {"findings": []}
        result, why = rules.verdict(a.exit_code, checks, found["findings"], outside, barred)
        # a fix's rebuild is never blamed: it would blame a later stage and loop through the reviser
        blame = self._blame(a.stage, checks) if why == "check failed" and not a.fix else {}
        saved = add_attempt(s, {**base, "result": result, "why": why, **check_fields, "checks": checks,
                                "measured": found["findings"], "tests_outside": tests_outside, **blame})
        self._save_stage(a.stage, saved)
        attempt = saved["record"]["attempts"][-1]
        return {"stage": a.stage, "attempt": attempt["n"], "result": attempt["result"], "why": attempt["why"],
                "outside": outside, "checks": checks, "measured": found["findings"]}

    def checks(self, sid: str) -> int:
        """Run stage sid's checks and measure its change, printing each; 0 when all pass and nothing is high."""
        pj, stages = self._started()
        tree, started = self._fingerprint(), self._utc()
        brief = _stage_of(stages, sid)["brief"]
        checks = [self._run_check(c, sid) for c in brief["checks"]]
        found = self._measured(pj, brief)
        for line in render.measure_lines(sid, found):
            print(line, file=sys.stderr, flush=True)
        if commands_dir := os.environ.get("CLAUDE_BUILD_COMMANDS"):
            files.save_json(os.path.join(os.path.dirname(os.path.normpath(commands_dir)), "checks.json"),
                            {"stage": sid, "checks": checks, "fingerprint": tree, "started": started})
        return 1 if any(c["exit"] for c in checks) or self.measurer.is_high(found) else 0

    def can_try(self, sid: str, model: str, effort: str) -> tuple[bool, str]:
        """(whether the pair may try stage sid, the blocking attempt as a JSON line); pins the brief's revision."""
        _, stages = self._started()
        s = _stage_of(stages, sid)
        pinned = pin_revision(s)
        if pinned is not s:
            self._save_stage(sid, pinned)
        blocking = rules.can_try(_attempts(pinned), model, effort, pinned["brief"]["revision"])
        return blocking is None, json.dumps(blocking) if blocking else ""

    def reject(self, sid: str, why: str) -> None:
        """Mark stage sid's accepted, uncommitted attempt rejected for why."""
        _, stages = self._started()
        s = _stage_of(stages, sid)
        self._save_stage(sid, _with_attempts(s, _replaced(s, [_open_attempt(s, sid)], result="rejected", why=why)))

    def commit(self, sid: str, suffix: str, trailers: list[str]) -> str:
        """Commit stage sid's changed files with its trailers and the extra trailers; the commit."""
        pj, stages = self._started()
        s = _stage_of(stages, sid)
        x = _open_attempt(s, sid)
        now = set(self.git.changed_paths()) - set(pj["record"]["preexisting"])
        paths = [p for p in _brief_files(s) + x.get("tests_outside", []) if p in now]
        if not paths and not (s["brief"].get("session_only") or stage_status(s) == "reopened"):
            raise Declined(f"no changed files for {sid}")
        earlier = [y for y in _attempts(s) if y["fix"] == x["fix"]
                   and y["result"] in ("failed", "stopped", "rejected") and not y["commit"]]
        needs = self._needs(x, s, pj["record"]["start_commit"])
        lines = [f"{'Fixes-Stage' if x['fix'] else 'Stage'}: {sid}", f"Plan: {os.path.relpath(self.pdir, self.top)}",
                 f"Needs: {needs}", f"Tool: {x['tool']}", f"Model: {x['model']}", f"Effort: {x['effort']}",
                 f"Attempt: {len(earlier) + 1}", *render.usage_trailers(x),
                 *map(render.earlier_line, earlier), *trailers]
        subject = f"{sid} {s['brief']['title']}" + (f" {suffix}" if suffix else "")
        sha = self.git.commit(paths, subject + "\n\n" + "\n".join(lines))
        self._save_stage(sid, _with_attempts(s, _replaced(s, earlier + [x], commit=sha), commit=sha))
        render_plan(self.plan_dir)
        return sha

    def commit_tests(self, paths: list[str], trailers: list[str]) -> str:
        """Commit the test writer's paths, each a test file or CONVENTIONS.md, with a Phase trailer and the extra
        trailers; the commit. Declined for another path or none."""
        other = [p for p in paths if not (is_test(p) or p == "CONVENTIONS.md")]
        if other or not paths:
            raise Declined(f"not a test file: {other[0]}" if other else "no test files to commit")
        phase = os.path.relpath(self.pdir, self.top)
        return self.git.commit(paths, f"{os.path.basename(self.pdir)} tests\n\n" + "\n".join([f"Phase: {phase}", *trailers]))

    def spend(self) -> float:
        """The phase's premium spend."""
        pj, stages = self._started()
        attempts = itertools.chain.from_iterable(map(_attempts, stages.values()))
        return rules.spend(pj["record"].get("runs", []) + list(attempts))

    def finish(self, stopped: bool, trailers: list[str]) -> str | None:
        """Unless stopped, refuse an unbuilt stage or an invalid review, set the built commit and re-render; then
        commit the plan directory with a Phase trailer and the extra trailers. The line to print: the commit, or
        why the plan directory is not committed."""
        pj, stages = self._started()
        if not stopped:
            self._built(pj, stages)
        where = os.path.relpath(self.plan_dir, self.top)
        if where == ".." or where.startswith("../"):
            return "not committed: the plan directory is outside the repository"
        if self._git("check-ignore", "-q", where).code == 0:
            return "not committed: git ignores the plan directory"  # a plan kept out of the repository
        subject = f"Phase {os.path.basename(self.pdir)[:2]} {'stopped' if stopped else 'built'}: status and notes"
        phase = f"Phase: {os.path.relpath(self.pdir, self.top)}"
        return self.git.commit([where], subject + "\n\n" + "\n".join([phase, *trailers]))

    def _built(self, pj, stages):
        """Refuse an invalid review file or a stage not done; else set the phase's built commit and re-render."""
        present = [n for n in REVIEW_FILES if n == "review.json" or os.path.isfile(os.path.join(self.pdir, n))]
        problems = list(itertools.chain.from_iterable(review_problems(os.path.join(self.pdir, n)) for n in present))
        states = {sid: stage_status(s) for sid, s in stages.items()}
        unbuilt = [{"file": f"{sid}.json", "where": sid,
                    "msg": "stage is reopened" if state == "reopened" else "stage has no commit"}
                   for sid, state in states.items() if state != "done"]
        if problems or unbuilt:
            raise Refused(problems + unbuilt, 1)
        ours = {s["record"]["commit"] for s in stages.values()}
        log = self._git("log", "--format=%h", "--abbrev=7", f"{pj['record']['start_commit']}..HEAD")
        if log.code:
            raise ValueError(f"git log: {(log.err + log.out).strip()}")
        last = next(h for h in log.out.split() if any(c.startswith(h) or h.startswith(c) for c in ours))
        self._save_phase(pj, built=last)
        render_plan(self.plan_dir)

    def _needs(self, x, s, start):
        """The attempt's routed needs; for one recorded without routing, stage s's at the phase's start."""
        routed = x.get("routed")
        return needs_arg(routed["needs"] if routed else needs(dimensions(s["brief"], self.git, start, by_driver(s))))

    def _git(self, *args):
        return self.runner.run(["git", "-C", self.top, *args], self.top)

    def _checked(self):
        """(phase.json, {stage id: stage file}, problems): the schemas, then the revision check; ValueError for a
        folder that is not a phase's."""
        name = os.path.basename(self.pdir)
        if not name[:2].isdigit():
            raise ValueError(f"phase folder must be named NN-name: {self.phase_dir}")
        if not os.path.isfile(os.path.join(self.pdir, "phase.json")):
            raise ValueError(f"missing {os.path.join(self.phase_dir, 'phase.json')}")
        pj, problems = load_checked(os.path.join(self.pdir, "phase.json"), schema("phase"), f"{name}/phase.json")
        names = sorted(filter(STAGE_FILE.fullmatch, os.listdir(self.pdir)),
                       key=lambda n: [int(x) for x in n[:-5].split(".")])
        loaded = {n[:-5]: load_checked(os.path.join(self.pdir, n), self._stage_schema(n), f"{name}/{n}") for n in names}
        stages = {sid: s for sid, (s, _) in loaded.items() if s is not None}
        missing = [] if loaded else [problem(f"{name}/phase.json", "-", "missing", f"no stage files in {name}")]
        revisions = list(itertools.chain.from_iterable(revision_problems(sid, {**s, "file": f"{name}/{sid}.json"})
                                                   for sid, s in stages.items()))
        stage_found = list(itertools.chain.from_iterable(found for _, found in loaded.values()))
        return pj, stages, problems + stage_found + missing + revisions

    def _stage_schema(self, name):
        """outline_schema for a format-3 plan's stage file holding only an outline, else the stage schema."""
        try:
            outline = is_outline(files.load_json(os.path.join(self.pdir, name))["brief"]) and \
                files.load_json(os.path.join(self.plan_dir, "plan.json")).get("format") == LAYERED
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            outline = False  # load_checked reports the stage file's problem
        return outline_schema() if outline else schema("stage")

    def _started(self):
        """(phase.json, {stage id: stage file}) of a valid, started phase; Refused (exit 5 when only a revision is
        wrong, else 2) or ValueError otherwise."""
        pj, stages, problems = self._checked()
        if problems:
            # a brief edited without a higher revision keeps exit 5; any other problem is exit 2
            raise Refused(problems, 5 if all(p["kind"] == "revision" for p in problems) else 2)
        if not pj["record"].get("start_commit"):
            raise ValueError(f"{self.phase_dir} has no start_commit: run start first")
        return pj, stages

    def _save_phase(self, pj, **fields):
        files.save_json(os.path.join(self.pdir, "phase.json"), {**pj, "record": {**pj["record"], **fields}})

    def _save_stage(self, sid, s):
        files.save_json(os.path.join(self.pdir, f"{sid}.json"), s)

    def _refused_cases(self, a, record, brief):
        """The why of the test cases a's call added but may not, record phase.json's, else empty. RuntimeError when the
        tree before the call or a commit of the phase cannot be counted."""
        old = count_cases(self.git, a.before or working_tree(self.git, record["preexisting"]))
        try:
            new = count_cases(self.git, working_tree(self.git))
        except RuntimeError as e:
            return f"test cases not counted: {e}"
        plan_rel, phase = (os.path.relpath(p, self.top) for p in (self.plan_dir, self.pdir))
        added = rules.call_cases(old, new, plan_rel)
        refused = rules.refused_cases(a.role, brief, added)
        if refused or not added:
            return refused
        build = os.path.join(self.plan_dir, "build.json")
        limit = phase_limit(files.load_json(build) if os.path.exists(build) else {})
        own = self._outside(self.git.changed_paths(), record["preexisting"])[0]
        try:
            count_cases(self.git, working_tree(self.git, own))
        except RuntimeError as e:
            open_charges(self.git, record["start_commit"], phase, [])  # raises when a commit is what cannot be counted
            return f"test cases not counted: without the user's uncommitted files: {e}"
        charged = open_charges(self.git, record["start_commit"], phase, own)
        return case_refusal(phase, limit, rules.outside_folder(charged, plan_rel))

    def added_tests(self, preexisting: list[str]) -> list[str]:
        """The test functions the uncommitted change adds, as `path::name`; paths changed before the phase and
        the plan folder left out."""
        paths = [p for p in self._outside(self.git.changed_paths(), preexisting)[0] if is_test(p)]
        return rules.added_tests({p: (self.git.show("HEAD", p) or "", self._text(p)) for p in paths})

    def _text(self, path):
        try:
            with open(os.path.join(self.top, path), encoding="utf-8") as f:
                return f.read()
        except (OSError, UnicodeDecodeError):
            return ""

    def _outside(self, changed, allowed, fix=False, fix_tests=()):
        """(outside, tests_outside) of the changed paths against the allowed ones; caches and the plan folder are
        never outside."""
        plan_rel = os.path.relpath(self.plan_dir, self.top)
        return rules.scope(changed, {"files": [{"path": p} for p in allowed]}, fix, fix_tests, plan_rel)

    def _gate_checks(self, a, commands, gated):
        """(checks, the attempt's check fields): the builder's checks when reusable, else a run when gated."""
        clock = self.runner.clock
        reused = self._reused(a.reuse, a.stage, commands) if gated else []
        for c in reused if a.live else []:
            print(render.reused_line(a.stage, c["cmd"]), file=sys.stderr, flush=True)
        started, begun = self._utc(), clock.monotonic()
        checks = reused or ([self._run_check(c, a.live and a.stage) for c in commands] if gated else [])
        times = {"check_started": started, "check_seconds": round(clock.monotonic() - begun)} if checks else {}
        return checks, {**times, **({"checks_reused": True} if reused else {})}

    def _reused(self, path, sid, commands):
        if not path or not os.path.exists(path):
            return []
        return rules.reused(files.load_json(path), sid, commands, self._fingerprint())

    def _run_check(self, cmd, live_stage):
        """One check's entry: its command, exit, seconds and, when it failed, its last TAIL output lines; with
        live_stage, its output streams to stderr as it runs."""
        begun = self.runner.clock.monotonic()
        _echo(live_stage, f"$ {cmd}")
        proc = self.runner.spawn(["sh", "-c", cmd], self.top, None, None)
        lines = []
        for line in proc.lines(TICK):
            if line is not None:
                lines.append(line.rstrip("\r\n"))
                _echo(live_stage, lines[-1])
        code = proc.wait()
        _echo(live_stage, f"exit {code}")
        return {"cmd": cmd, "exit": code, "seconds": round(self.runner.clock.monotonic() - begun),
                "tail": "\n".join(lines[-TAIL:]) if code else ""}

    def _blame(self, sid, checks):
        """The blocked attempt's fields when another stage's commit broke each failed check, the first in check
        order named; else none."""
        pj, stages = self._started()
        start = pj["record"]["start_commit"]
        found = []
        for cmd in [c["cmd"] for c in checks if c["exit"]]:
            commit = self._break(cmd, start)
            stage = commit and self._commit_stage(stages, commit)
            if stage in (None, "", sid):
                return {}
            found.append((cmd, stage, commit))
        cmd, stage, commit = found[0]
        return {"result": "blocked", "why": f"check {cmd} broken by stage {stage} at {commit[:7]}",
                "blamed": {"stage": stage, "commit": commit}}

    def _break(self, cmd, start):
        """The commit after the last one since start at which cmd passes, so a repaired and broken again check names
        the latest break; None when cmd fails at start or passes at HEAD."""
        if not self._passes_at(cmd, start):
            return None
        log = self._git("rev-list", "--first-parent", f"{start}..HEAD")
        if log.code:
            raise ValueError(f"git rev-list: {(log.err + log.out).strip()}")
        broke = None
        for commit in log.out.split():  # newest first
            if self._passes_at(cmd, commit):
                return broke
            broke = commit
        return broke

    def _passes_at(self, cmd, commit):
        with self.git.worktree(commit) as where:
            return self.runner.run(["sh", "-c", cmd], where).code == 0

    def _commit_stage(self, stages, commit):
        """The stage of commit: its Stage or Fixes-Stage trailer, as commit writes them, else the stage one of whose
        attempts carries it; None for neither."""
        trailers = self._git("show", "-s", "--format=%(trailers:key=Stage,key=Fixes-Stage,valueonly)", commit)
        named = trailers.out.split()
        return named[0] if named else rules.carried_by(stages, commit)

    def _fingerprint(self):
        """A hash over HEAD and each uncommitted path outside the plan folder with its content hash, or absent."""
        h = hashlib.sha256(self.git.head().encode())
        for p in sorted(self._outside(self.git.changed_paths(), ())[0]):
            h.update(f"\0{p}\0{_content_hash(os.path.join(self.top, p))}".encode())
        return h.hexdigest()

    def _measured(self, pj, brief):
        """The measurer's result for the stage's uncommitted change against HEAD."""
        preexisting, existing = pj["record"]["preexisting"], self.measurer.plan_existing(self.plan_dir)
        return self.measurer.measure_stage(self.top, "HEAD", self.plan_dir, preexisting, brief, existing)

    def _utc(self):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.runner.clock.now()))


def _stage_of(stages, sid):
    if sid not in stages:
        raise ValueError(f"stage {sid} has no stage file")
    return stages[sid]


def _buildable(stages, a):
    """Stage a.stage, when a may record a build of it; ValueError (exit 2, nothing logged) otherwise."""
    s = _stage_of(stages, a.stage)
    if a.model == "orchestrator" and not s["brief"].get("session_only"):
        raise ValueError(f"stage {a.stage} is not session_only: the orchestrator may not build it")
    if s["record"].get("commit") and not a.fix:
        raise ValueError(f"stage {a.stage} already has a commit: pass --fix to record its rebuild")
    return s


def _attempts(s):
    return s["record"].get("attempts", [])


def _open_attempt(s, sid):
    """Stage sid's last accepted, uncommitted attempt; Declined when it has none."""
    found = next((x for x in reversed(_attempts(s)) if x["result"] == "accepted" and not x["commit"]), None)
    if found is None:
        raise Declined(f"no accepted, uncommitted attempt for {sid}")
    return found


def _replaced(s, marked, **fields):
    """The stage's attempts with fields set on the ones in marked."""
    return [{**y, **fields} if any(y is m for m in marked) else y for y in _attempts(s)]


def _with_attempts(s, attempts, **fields):
    return {**s, "record": {**s["record"], "attempts": attempts, **fields}}


def review_problems(path):
    """One review file's problems: its schema, then the practice finding rules the schema cannot state."""
    label = os.path.basename(path)
    if not os.path.isfile(path):
        raise ValueError(f"missing {path}")
    try:
        with open(path) as f:
            data = json.load(f)
    except ValueError as e:
        return [{"file": label, "where": "/", "msg": f"not valid JSON: {e}"}]
    found = [{"file": label, "where": w or "/", "msg": m} for w, m in files.validate(data, schema("review"))]
    return found or list(itertools.chain.from_iterable(_practice_problems(label, i, f)
                                                   for i, f in enumerate(data["findings"])))


def _practice_problems(label, i, f):
    """A practice finding's problems: its type's kind, a level, and high only as blocking."""
    kinds = PRACTICE_KINDS.get(f["type"], set())
    broken = [(kinds and f.get("kind") not in kinds, f"kind {f.get('kind')!r} is not one of {sorted(kinds)}"),
              (kinds and "level" not in f, f"a {f['type']} finding needs a level"),
              (f.get("level") == "high" and f["severity"] != "blocking", "a high finding needs severity blocking")]
    return [{"file": label, "where": f"/findings/{i}", "msg": m} for hit, m in broken if hit]


def _brief_files(s):
    return [f["path"] for f in s["brief"]["files"]]


def _content_hash(full):
    if not os.path.isfile(full):
        return "absent"
    with open(full, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _echo(live_stage, text):
    if live_stage:
        print(render.check_line(live_stage, text), file=sys.stderr, flush=True)
