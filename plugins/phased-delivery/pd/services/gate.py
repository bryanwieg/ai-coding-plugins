"""The gate of a phase's stages: the start state, the record of each attempt and run, the checks, rejection,
the stage commit, the premium spend and the phase's finish, as build-check does them."""

import hashlib
import json
import os
import re
import sys
import time

from pd.data import files
from pd.data.plan import SCHEMAS, SKILLS
from pd.data.records import add_attempt, add_run, brief_hash, pin_revision, stage_status
from pd.effects.legacy import Legacy
from pd.render import gate as render
from pd.rules import gate as rules
from pd.rules.load import needs, needs_arg
from pd.services.load import dimensions

STAGE_FILE = re.compile(r"\d\d\.\d+\.json")
RUNS = ("review", "prepare", "revise")  # logged in phase.json for spend only
OPTIONAL_FIELDS = ("started", "seconds", "beyond_pack", "test_runs", "output_tokens", "model_seconds", "feedback", "routed")
TAIL = 20  # output lines kept of a failing check, for the next try
TICK = 60.0  # seconds a check's output may be silent before its reader looks again
REVIEW_FILES = ("review.json", "review-structure.json", "review-reuse.json", "review-r2.json",
                "review-structure-r2.json", "review-reuse-r2.json")
PRACTICE_KINDS = {"structure": {"limit", "growth", "split", "dense", "boundary", "pattern"},
                  "leftover": {"orphan", "unreferenced", "residue"},
                  "reuse": {"duplicate", "forbidden", "candidate", "existing"}}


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
        """Validate the phase and write HEAD and the paths already changed into its record; on resume add the
        paths changed since."""
        pj, stages, problems = self._checked()
        if problems:
            raise Refused(problems, 5 if all(p["kind"] == "revision" for p in problems) else 1)
        now, rec = self.git.changed_paths(), pj["record"]
        if rec.get("start_commit"):
            # resume: keep paths changed since the last run, so a restore never deletes or reverts them
            known = set(rec["preexisting"]).union(*map(_brief_files, stages.values()))
            new = self._outside(now, known)[0]
            if new:
                self._save_phase(pj, preexisting=rec["preexisting"] + new)
            return
        name = os.path.basename(self.pdir)
        dirty = sum((_dirty(f"{name}/{sid}.json", sid, s, now) for sid, s in stages.items()), [])
        if dirty:
            raise Refused(dirty, 1)
        self._save_phase(pj, start_commit=self.git.head(), preexisting=now)

    def record(self, args) -> dict:
        """Log an attempt, or a review, prepare or revise run, from args (record's options); gate an attempt.
        The printed line: {stage, attempt, result, outside, checks, measured}."""
        a = args
        pj, stages = self._started()
        base = {"n": 0, "fix": a.fix, "tool": a.tool, "model": a.model, "effort": a.effort, "exit": a.exit_code,
                "tokens": a.tokens, "cost": a.cost, "cap": a.cap, "tool_calls": a.tool_calls, "premium": a.premium,
                "why": "", "commit": "", **{k: getattr(a, k) for k in OPTIONAL_FIELDS if getattr(a, k) is not None}}
        if a.stage in RUNS:
            run = {"stage": a.stage, **base, "result": a.stage, "why": a.why or ""}
            files.save_json(os.path.join(self.pdir, "phase.json"), add_run(pj, run))
            return {"stage": a.stage, "attempt": 0, "result": a.stage, "outside": [], "checks": [], "measured": []}
        s = pin_revision(_buildable(stages, a))
        uncommitted = (_brief_files(x) for x in stages.values() if not x["record"].get("commit"))
        allowed = {*_brief_files(s), *pj["record"]["preexisting"]}.union(*uncommitted)
        outside, tests_outside = self._outside(self.git.changed_paths(), allowed, a.fix, a.fix_tests)
        gated = not a.exit_code and not outside
        checks, check_fields = self._gate_checks(a, s["brief"]["checks"], gated)
        found = self._measured(pj, s["brief"]) if gated else {"findings": []}
        result, why = rules.verdict(a.exit_code, checks, found["findings"], outside)
        saved = add_attempt(s, {**base, "result": result, "why": why, **check_fields, "checks": checks,
                                "measured": found["findings"], "tests_outside": tests_outside})
        files.save_json(os.path.join(self.pdir, f"{a.stage}.json"), saved)
        return {"stage": a.stage, "attempt": saved["record"]["attempts"][-1]["n"], "result": result,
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
        commands_dir = os.environ.get("CLAUDE_BUILD_COMMANDS")
        if commands_dir:
            files.save_json(os.path.join(os.path.dirname(os.path.normpath(commands_dir)), "checks.json"),
                            {"stage": sid, "checks": checks, "fingerprint": tree, "started": started})
        return 1 if any(c["exit"] for c in checks) or self.measurer.is_high(found) else 0

    def can_try(self, sid: str, model: str, effort: str) -> tuple[bool, str]:
        """(whether the pair may try stage sid, the blocking attempt as a JSON line); pins the brief's revision."""
        _, stages = self._started()
        s = _stage_of(stages, sid)
        pinned = pin_revision(s)
        if pinned is not s:
            files.save_json(os.path.join(self.pdir, f"{sid}.json"), pinned)
        blocking = rules.can_try(_attempts(pinned), model, effort, pinned["brief"]["revision"])
        return blocking is None, json.dumps(blocking) if blocking else ""

    def reject(self, sid: str, why: str) -> None:
        """Mark stage sid's accepted, uncommitted attempt rejected for why."""
        _, stages = self._started()
        s = _stage_of(stages, sid)
        x = _open_attempt(s, sid)
        files.save_json(os.path.join(self.pdir, f"{sid}.json"),
                        _with_attempts(s, _replaced(s, [x], result="rejected", why=why)))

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
        needs = self._needs(x, s["brief"], pj["record"]["start_commit"])
        lines = _trailers(sid, os.path.relpath(self.pdir, self.top), needs, x, len(earlier) + 1)
        subject = f"{sid} {s['brief']['title']}" + (f" {suffix}" if suffix else "")
        sha = self.git.commit(paths, subject + "\n\n" + "\n".join(lines + [_earlier_line(y) for y in earlier] + trailers))
        files.save_json(os.path.join(self.pdir, f"{sid}.json"),
                        _with_attempts(s, _replaced(s, earlier + [x], commit=sha), commit=sha))
        Legacy(self.runner).render_plan(self.plan_dir)
        return sha

    def spend(self) -> float:
        """The phase's premium spend."""
        pj, stages = self._started()
        return rules.spend(pj["record"].get("runs", []) + [x for s in stages.values() for x in _attempts(s)])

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
        problems = sum((_review_problems(os.path.join(self.pdir, n)) for n in present), [])
        unbuilt = [{"file": f"{sid}.json", "where": sid,
                    "msg": "stage is reopened" if state == "reopened" else "stage has no commit"}
                   for sid, state in ((sid, stage_status(s)) for sid, s in stages.items()) if state != "done"]
        if problems or unbuilt:
            raise Refused(problems + unbuilt, 1)
        ours = {s["record"]["commit"] for s in stages.values()}
        log = self._git("log", "--format=%h", "--abbrev=7", f"{pj['record']['start_commit']}..HEAD")
        if log.code:
            raise ValueError(f"git log: {(log.err + log.out).strip()}")
        last = next(h for h in log.out.split() if any(c.startswith(h) or h.startswith(c) for c in ours))
        self._save_phase(pj, built=last)
        Legacy(self.runner).render_plan(self.plan_dir)

    def _needs(self, x, brief, start):
        """The attempt's routed needs; for one recorded without routing, the brief's at the phase's start."""
        return needs_arg(x["routed"]["needs"] if x.get("routed") else needs(dimensions(brief, self.git, start)))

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
        pj, problems = _load_checked(os.path.join(self.pdir, "phase.json"), "phase", f"{name}/phase.json")
        loaded = {n[:-5]: _load_checked(os.path.join(self.pdir, n), "stage", f"{name}/{n}")
                  for n in sorted((n for n in os.listdir(self.pdir) if STAGE_FILE.fullmatch(n)),
                                  key=lambda n: [int(x) for x in n[:-5].split(".")])}
        stages = {sid: s for sid, (s, _) in loaded.items() if s is not None}
        missing = [] if loaded else [_problem(f"{name}/phase.json", "-", "missing", f"no stage files in {name}")]
        revisions = sum((_revision_problems(sid, s, f"{name}/{sid}.json") for sid, s in stages.items()), [])
        return pj, stages, problems + sum((found for _, found in loaded.values()), []) + missing + revisions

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

    def _outside(self, changed, allowed, fix=False, fix_tests=False):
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

    def _fingerprint(self):
        """A hash over HEAD and each uncommitted path outside the plan folder with its content hash, or absent."""
        h = hashlib.sha256(self.git.head().encode())
        for p in sorted(self._outside(self.git.changed_paths(), ())[0]):
            h.update(f"\0{p}\0{_content_hash(os.path.join(self.top, p))}".encode())
        return h.hexdigest()

    def _measured(self, pj, brief):
        """The measurer's result for the stage's uncommitted change against HEAD."""
        existing = files.load_json(os.path.join(self.plan_dir, "plan.json"))["existing"]
        return self.measurer.measure_stage(self.top, "HEAD", self.plan_dir, pj["record"]["preexisting"], brief,
                                           existing)

    def _utc(self):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.runner.clock.now()))


def _problem(file, where, kind, msg):
    return {"file": file, "where": where, "kind": kind, "msg": msg, "level": "error"}


def _load_checked(path, schema, file):
    """(the file's data or None, problems), as plan-check loads a phase or stage file."""
    try:
        with open(path) as f:
            data = json.load(f)
    except OSError:
        return None, [_problem(file, "-", "missing", "not written yet")]
    except ValueError as e:
        return None, [_problem(file, "-", "json", f"not valid JSON: {e}")]
    # records written by older builds keep fields the schema has since dropped; plan-check accepts them too
    errs = [(w, m) for w, m in files.validate(data, files.load_json(os.path.join(SKILLS, SCHEMAS[schema])))
            if not (w.startswith("/record") and m.startswith("unknown field "))]
    return (None if errs else data), [_problem(file, w or "/", "schema", m) for w, m in errs]


def _revision_problems(sid, s, file):
    """plan-check's revision problems of stage sid: a brief changed since its revision was built, or a revision
    below one already built."""
    revs, rev = s["record"].get("revisions", {}), s["brief"]["revision"]
    bad = [n for n in revs if not n.isdecimal()]
    msgs = [f"stage {sid}: revisions keys {bad} are not revision numbers"] if bad else []
    if str(rev) in revs and revs[str(rev)] != brief_hash(s["brief"]):
        msgs.append(f"stage {sid}: the brief changed since revision {rev} was built; raise revision")
    elif any(int(n) > rev for n in revs if n.isdecimal()):
        msgs.append(f"stage {sid}: revision {rev} is lower than a revision already built")
    return [_problem(file, sid, "revision", m) for m in msgs]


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


def _dirty(file, sid, s, now):
    """Start's problem for each of stage sid's brief files already changed (in now) on the first start."""
    return [{"file": file, "where": sid, "msg": f"stage file already modified: {p}"} for p in _brief_files(s) if p in now]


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


def _trailers(sid, plan, needs_text, x, attempt):
    """The stage commit's trailers for its accepted attempt x, the attempt-th try."""
    return [f"{'Fixes-Stage' if x['fix'] else 'Stage'}: {sid}", f"Plan: {plan}", f"Needs: {needs_text}",
            f"Tool: {x['tool']}", f"Model: {x['model']}", f"Effort: {x['effort']}", f"Attempt: {attempt}",
            f"Tokens: {_count(x['tokens'])}", f"Cost: {_amount(x['cost'])}", f"Tool-Calls: {_count(x['tool_calls'])}",
            f"Seconds: {_count(x.get('seconds'))}", f"Beyond-Pack: {_count(x.get('beyond_pack'))}",
            f"Test-Runs: {_count(x.get('test_runs'))}", f"Output-Tokens: {_count(x.get('output_tokens'))}",
            f"Model-Seconds: {_count(x.get('model_seconds'))}"]


def _earlier_line(y):
    return f"Earlier-Attempt: {y['model']} {y['effort']} {_count(y['tokens'])} {y.get('seconds', '?')}s " \
        f"{' '.join(y['why'].split())}"


def _amount(x):
    return "unknown" if x is None else f"{x:.2f}"


def _count(x):
    return "unknown" if x is None else str(int(x))


def _review_problems(path):
    """One review file's problems: its schema, then the practice finding rules the schema cannot state."""
    label = os.path.basename(path)
    if not os.path.isfile(path):
        raise ValueError(f"missing {path}")
    try:
        with open(path) as f:
            data = json.load(f)
    except ValueError as e:
        return [{"file": label, "where": "/", "msg": f"not valid JSON: {e}"}]
    errs = files.validate(data, files.load_json(os.path.join(SKILLS, SCHEMAS["review"])))
    found = [{"file": label, "where": w or "/", "msg": m} for w, m in errs]
    return found or sum((_practice_problems(label, i, f) for i, f in enumerate(data["findings"])), [])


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
