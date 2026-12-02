#!/usr/bin/env python3
"""Run one phase of a plan end to end: prepare, build each stage, review, finish.

Usage:
  run-phase.py PHASE_DIR [--repo DIR] [--profiles PATH] [--work DIR]

PHASE_DIR is a plan's phase folder NN-name, holding phase.json and one stage
file per stage. The plan's build.json gives the project's instructions, the
commit subject suffix, the trailers and the command that runs the whole test
suite from the repository root ('' for none):
  {"instructions": [repo-relative paths], "subject_suffix": str, "trailers": [str], "suite": str}

The driver's feed goes to stderr and to feed.log in its work folder, whose
path is the first stderr line. The work folder, holding feed.log and a folder
per model call, is <plan dir>/runs/<phase dir>/<UTC start>/ (runs/ is ignored
by git through its own .gitignore) unless --work names another. The driver
prints a report: each stage and its result, the review findings and their
outcome, the halt if any, whether prepare ran, was skipped (nothing changed
since planning) or did not run (halted), that Codex is off, the phase's time by step (builds,
fixes, checks, suite, prepare, revise, review, from the records; entries
recorded without times are counted as unknown) and, for a finished phase,
stage-stats.sh's table. A Reads line after the time sums, over the calls'
records, the lines read beyond the context pack and the test runs.

When a step cannot go on, the driver writes a halt into phase.json's record,
{step, stage, reason, detail, next}, re-renders the plan and stops. `next`
says what the session does before rerunning; a rerun clears the halt and
resumes from the records.

Exit codes: 0 built; 10 halted (the halt is in phase.json's record); 2 usage.
"""

import argparse
import importlib.util
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
# set by the driver that re-executed this snapshot of the repo's plugin; removed so no check, suite or builder sees it
SNAPSHOT = os.environ.pop("PHASED_DELIVERY_SNAPSHOT", None)
_spec = importlib.util.spec_from_file_location("plan_check", os.path.join(HERE, "plan-check.py"))
plan_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plan_check)
_spec = importlib.util.spec_from_file_location("build_check", os.path.join(HERE, "build-check.py"))
build_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_check)
_spec = importlib.util.spec_from_file_location("practice_settings", os.path.join(HERE, "practice_settings.py"))
practice_settings = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(practice_settings)
_spec = importlib.util.spec_from_file_location("select_models", os.path.join(HERE, "select-models.py"))
select_models = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(select_models)

# What the session does about each halt before rerunning the driver.
NEXT = {
    "revise-failed": "Read the detail (the reviser's report and plan-check.py's errors, or build-check.py "
                     "start's refusal), correct the stage files by revising.md "
                     "or clean the working tree, then rerun.",
    "escalated": "The reviser says the problem is above this phase: settle it with the user in the spec, the "
                 "design or the plan, revise the stage files to match, then rerun.",
    "revise-capped": "The stage was revised twice for failures in this run, or the reviser found nothing to "
                     "change after a used-up ladder: go through its attempts and its brief with the user, revise "
                     "the brief and raise its revision, then rerun.",
    "builder-stopped": "Read the builder's report: correct the brief it could not build and raise its "
                       "revision, then rerun.",
    "brief-changed": "A brief changed without a higher revision: raise the stage's revision or restore the "
                     "brief, then rerun.",
    "record-changed": "A model call changed a record, which only the scripts write; the driver has already "
                      "restored it. Check that step's directions, named in the detail, with the user, then rerun.",
    "models-stale": "Refresh the model profiles as model-selection.md says, then rerun.",
    "session-only": "Build, record and commit the stage in the session before rerunning: a rerun restores "
                    "uncommitted stage files.",
    "build-error": "The build failed for a reason that is not the model's (sign-in, service): clear the "
                   "cause in the detail, then rerun.",
    "stalled": "A model call was stopped as stalled and its edits were undone: read the stall.md named in "
               "the detail first, then act on its What to check section, then rerun.",
    "review-capped": "The review call stopped at its cost cap, so there is no usable review file for that "
                     "pass: tell the user, and rerun when they agree; the review runs again.",
    "review-invalid": "A review file does not match review.schema.json or the practice finding rules: delete "
                      "it, then rerun so its pass reviews the phase again.",
    "plan-gap": "A review finding is a gap in the plan: revise the stage files by revising.md to cover it, "
                "then rerun.",
    "question": "A review finding is a question: answer it with the user, revise the plan by revising.md "
                "if the answer needs it, then rerun; the driver marks the finding answered.",
    "fix-failed": "The fix for a review finding failed: revise the stage's brief and raise its revision so "
                  "the driver rebuilds it, or settle the finding with the user, then rerun.",
    "practice-unresolved": "A stage's measured findings, named in the detail, were not resolved by its builds and "
                           "revisions: revise the whole plan once by revising.md for them, then rerun; if it "
                           "halts so again, stop: the user reviews the run and the skill.",
    "suite-failed": "build.json's suite still fails after the review's fixes: revise the brief of the stage at "
                    "fault and raise its revision, or with the user commit a repair or set suite to '', then rerun.",
}


def set_halt(pdir, plan_dir, halt):
    """Write the halt (None clears it) into phase.json's record and re-render the plan."""
    path = os.path.join(pdir, "phase.json")
    pj = plan_check.read_json(path)
    old = pj["record"].get("halts", [])
    if halt:
        halts = [*old, {**{k: halt[k] for k in ("step", "stage", "reason", "detail")},
                        "raised": build_check.utc_now(), "cleared": None}]
    else:  # the rerun that clears the halt closes its entry
        halts = [*old[:-1], {**old[-1], "cleared": old[-1]["cleared"] or build_check.utc_now()}] if old else []
    build_check.save(path, {**pj, "record": {**pj["record"], "halt": halt, **({"halts": halts} if halts else {})}})
    plan_check.render_plan(plan_dir)


SKILLS = os.path.join(os.path.dirname(HERE), "skills")
REVISE_GUIDE = os.path.join(SKILLS, "implement-in-phases", "revise-guide.md")
STAGE_BUILDER = os.path.join(SKILLS, "implement-in-phases", "stage-builder.md")
PHASE_REVIEWER = os.path.join(SKILLS, "implement-in-phases", "phase-reviewer.md")
GUIDES = {"conformance": PHASE_REVIEWER,
          "structure": os.path.join(SKILLS, "implement-in-phases", "structure-reviewer.md"),
          "reuse": os.path.join(SKILLS, "implement-in-phases", "reuse-reviewer.md")}
PRACTICE_PASSES = ("structure", "reuse")
STRUCTURE_MEASURED = {"limit", "growth", "split", "dense", "boundary"}  # the reuse pass gets every other kind
MIDDLE_SCORES = "J1R1C1K1P1V1S1"  # a total of 7 with no 2: the practice passes run on the middle pair
MAX_REVISIONS = 2  # failure-driven revisions of one stage in a run before the user is asked
SIZE_KINDS = ("limit", "growth", "split", "dense")  # measured kinds the reviser resolves before the ladder does
TOP_PLUS = "J2R2C2K2P2V2S2"  # scores whose --review route is the top+ pair
PRACTICE_CAUSES = ("Causes to check: the brief's line counts leave no room for its goal; the goal needs more "
                   "stages or functions; a contract or helper of the plan forces the code; the code to change is "
                   "outside the stage's files.")


BUILD_KEYS = {"instructions": list, "subject_suffix": str, "trailers": list, "suite": str}


class Tee:
    """stderr that also appends to the work folder's feed.log."""

    def __init__(self, stream, log):
        self.stream, self.log = stream, log

    def write(self, text):
        self.log.write(text)
        return self.stream.write(text)

    def flush(self):
        self.log.flush()
        self.stream.flush()


class Halt(Exception):
    """A step cannot go on: the reason (a key of NEXT), the detail, and where it happened."""

    def __init__(self, reason, detail, step="prepare", stage=None):
        super().__init__(reason, detail)
        self.reason, self.detail, self.step, self.stage = reason, detail, step, stage


# ---- tools

def sh(*cmd):
    return subprocess.run([str(x) for x in cmd], capture_output=True, text=True)


def py(script, *args):
    return sh(sys.executable, os.path.join(HERE, script), *args)


def say(text):
    print(f"[driver] {text}", file=sys.stderr, flush=True)


def follow(label, path, done):
    """Print the call's progress.log lines to stderr as they are written, until done is set and the file is read to its end."""
    while not os.path.exists(path):
        if done.wait(0.5) and not os.path.exists(path):
            return
    with open(path, "rb") as f:
        pending = b""
        while True:
            chunk = f.read()
            if not chunk:
                if done.is_set():
                    return
                time.sleep(0.5)
                continue
            *lines, pending = (pending + chunk).split(b"\n")
            for line in lines:
                print(f"[{label}] {line.decode()}", file=sys.stderr, flush=True)


def last(text):
    lines = [x for x in text.splitlines() if x.strip()]
    return lines[-1].strip() if lines else ""


PROCESS = re.compile(r"^Process: (.*)$", re.MULTILINE)


def process_feedback(text):
    """The report's last Process line, trimmed: {} for none, any case, or no line."""
    found = [x.strip() for x in PROCESS.findall(text)]
    return {"feedback": found[-1]} if found and found[-1] and found[-1].lower() != "none" else {}


def must(r, what, ok=(0,)):
    """The finished command, or a halt: brief-changed for exit 5, build-error for any other exit not in OK."""
    if r.returncode == 5:
        raise Halt("brief-changed", r.stdout.strip() or last(r.stderr))
    if r.returncode not in ok:
        raise Halt("build-error", f"{what}: {last(r.stderr) or last(r.stdout)}")
    return r


def restore(c, paths=None):
    """Put PATHS back as HEAD has them; by default every uncommitted path but the plan's and the preexisting ones."""
    if paths is None:
        kept = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["record"].get("preexisting", [])
        plan_rel = build_check.rel(c.top, c.plan_dir)
        paths = [p for p in build_check.changed_paths(c.top) if p not in kept
                 and not build_check.is_cache(p) and not build_check.in_dir(p, plan_rel)]
    for p in paths:
        if sh("git", "-C", c.top, "cat-file", "-e", f"HEAD:{p}").returncode == 0:
            build_check.git(c.top, "restore", "--source=HEAD", "--staged", "--worktree", "--", p)
        else:
            build_check.git(c.top, "rm", "-q", "--cached", "--ignore-unmatch", "--", p)
            if os.path.lexists(os.path.join(c.top, p)):
                os.remove(os.path.join(c.top, p))


def plan_docs(plan_dir):
    """{path: content} of every phase.json and stage file of the plan."""
    dirs = [os.path.join(plan_dir, ph["dir"]) for ph in plan_check.read_json(os.path.join(plan_dir, "plan.json"))["phases"]]
    return {os.path.join(d, n): plan_check.read_json(os.path.join(d, n))
            for d in dirs for n in ["phase.json"] + plan_check.stage_files(d)}


def plan_files(plan_dir):
    """Every file under the plan folder but the driver's logs under runs/."""
    runs = os.path.join(plan_dir, "runs")
    return {os.path.join(d, n) for d, _, names in os.walk(plan_dir) for n in names
            if not build_check.in_dir(d, runs)}


def guard(before, keep_briefs):
    """Undo what a model call may not change in the plan: (a record changed, a brief changed and was restored)."""
    def now(path):
        try:
            doc = plan_check.read_json(path)
        except (OSError, ValueError):
            return None
        return doc if isinstance(doc, dict) else None
    after = {p: now(p) for p in before}
    for p, old in before.items():
        new = after[p]
        right = old if new is None or keep_briefs else {**new, "record": old["record"]}
        if right != new:
            build_check.save(p, right)
    records = any(after[p] is None or after[p].get("record") != old["record"] for p, old in before.items())
    briefs = keep_briefs and any(after[p] is not None and after[p].get("brief") != old["brief"]
                                 for p, old in before.items())
    return records, briefs


def route(c, *options):
    r = must(py("select-models.py", "route", c.available, *c.profiles, *options), "route")
    return json.loads(r.stdout)


def call(c, label, guide, inputs, pair, keep_briefs, what, *flags):
    """One model call through claude-build.sh: {exit, tokens, cost, line (the report's last), stderr, edited}.

    WHAT and FLAGS record a stalled try (build-check.py record), so its cap counts in the premium spend."""
    out = os.path.join(c.work, f"{len(os.listdir(c.work)) + 1:02d}-{label}")
    before = plan_docs(c.plan_dir)
    present = plan_files(c.plan_dir)
    for n in range(1, 3):  # a call stalled by the model or a command is undone and run once more
        if n > 1:  # the stalled try's folder is kept beside the rerun's
            os.rename(out, f"{out}.stalled-{n - 1}")
        os.makedirs(out)
        given = "\n## Inputs\n\n" + "\n".join(inputs) + "\n"
        inputs_path = os.path.join(out, "inputs.md")  # the guide goes as GUIDE, cached in the system prompt
        with open(inputs_path, "w") as f:
            f.write(given)
        with open(guide) as g, open(os.path.join(out, "prompt.md"), "w") as f:  # the whole call, for reading
            f.write(g.read() + given)
        print(f"[{label}] {pair['model']} {pair['effort']}, cap ${pair['cap_usd']}; progress: {out}/progress.log",
              file=sys.stderr, flush=True)
        done = threading.Event()
        watcher = threading.Thread(target=follow, args=(label, os.path.join(out, "progress.log"), done), daemon=True)
        watcher.start()
        started, begun = build_check.utc_now(), time.monotonic()
        r = sh("sh", os.path.join(HERE, "claude-build.sh"), c.top, inputs_path, pair["model"], pair["effort"],
               pair["cap_usd"], out, guide)
        timed = {"started": started, "seconds": round(time.monotonic() - begun)}
        done.set()
        watcher.join()
        if r.returncode not in (7, 10):
            break
        for p, doc in before.items():
            build_check.save(p, doc)
        restore(c, [build_check.rel(c.top, p) for p in sorted(plan_files(c.plan_dir) - present)])
        restore(c)
        # recorded after the undo, which puts the plan's files back as they were
        must(record(c, what, pair, {"exit": r.returncode, "tokens": "unknown", "cost": "unknown", **timed,
                                    **measures(c, out)}, *flags), "record", (0, 4))
        before = plan_docs(c.plan_dir)  # the guard's baseline now holds that record
        stall = os.path.join(out, "stall.md")
        with open(stall) as f:
            verdict = f.readline().strip()
        if r.returncode == 10:  # a background task or hung commands would only stall again
            raise Halt("stalled", f"the {label} call stalled: {verdict}; see {stall}")
    else:
        raise Halt("stalled", f"the {label} call stalled twice: {verdict}; see {stall}")
    records, briefs = guard(before, keep_briefs)
    added = sorted(plan_files(c.plan_dir) - present) if keep_briefs else []  # the reviser may add stage files
    restore(c, [build_check.rel(c.top, p) for p in added])
    if records:
        raise Halt("record-changed", f"the {label} call changed a record; its directions: {guide}")
    printed = dict(re.findall(r"^(Tokens|Cost|Output-Tokens|Model-Seconds): (\S+)$", r.stdout, re.MULTILINE))
    speed = {k.lower().replace("-", "_"): int(v) for k, v in printed.items()
             if k in ("Output-Tokens", "Model-Seconds") and v.isdigit()}
    report_path = os.path.join(out, "report.md")
    text = open(report_path).read() if os.path.isfile(report_path) else ""
    return {"exit": r.returncode, "tokens": printed.get("Tokens", "unknown"), "cost": printed.get("Cost", "unknown"),
            "line": last(PROCESS.sub("", text)), **process_feedback(text), "stderr": last(r.stderr), "edited": briefs or bool(added), "folder": out, **timed, **measures(c, out), **speed}


OPS = set(";&|<>()\n")
RUNS = (["go", "test"], ["npm", "test"], ["yarn", "test"], ["pnpm", "test"], ["cargo", "test"])


def measures(c, out):
    """{beyond_pack, test_runs} of the call whose folder is OUT, from its stream.jsonl; {} without one."""
    stream = os.path.join(out, "stream.jsonl")
    if not os.path.isfile(stream):
        return {}
    with open(os.path.join(out, "inputs.md")) as f:
        excerpts = [(p, int(a), int(b)) for p, a, b in re.findall(r"^### (.+):(\d+)-(\d+)$", f.read(), re.MULTILINE)]
    reads, runs = [], 0
    for b in tool_uses(stream):
        args = b.get("input") or {}
        if b.get("name") == "Read" and args.get("file_path"):
            path, first, limit = os.path.join(c.top, args["file_path"]), int(args.get("offset") or 1), args.get("limit")
            if limit or length(path) is not None:
                reads += span(c, path, first, first + int(limit or 2000) - 1)
        elif b.get("name") == "Bash" and args.get("command"):
            here = c.top
            for words, out_on in commands(args["command"]):
                if words[0] == "cd" and len(words) > 1:
                    here = os.path.join(here, words[1])
                runs += tested(words)
                reads += [] if out_on else [x for path, a, z in read_by(words) for x in span(c, os.path.join(here, path), a, z)]
    beyond = sum(1 for path, a, z in reads for n in range(a, z + 1)
                 if not any(p == path and x <= n <= y for p, x, y in excerpts))
    return {"beyond_pack": beyond, "test_runs": runs}


def tool_uses(stream):
    """The tool_use blocks of the stream's assistant events, a subagent's included."""
    with open(stream) as f:
        for line in f:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            message = event.get("message") if isinstance(event, dict) and event.get("type") == "assistant" else None
            content = message.get("content") if isinstance(message, dict) else None
            yield from (b for b in content or [] if isinstance(b, dict) and b.get("type") == "tool_use")


def length(path):
    try:
        with open(path, "rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return None


def span(c, path, first, last):
    """[(path, first, last)] of lines read, the path repository-relative when inside it and LAST clipped to the
    file's length when it can be read; LAST None is the file's last line, so nothing for a file not readable."""
    full, size = os.path.normpath(path), length(path)
    rel = os.path.relpath(full, c.top)
    key = full if rel == ".." or rel.startswith("../") else rel
    end = last if size is None else size if last is None else min(last, size)
    return [] if end is None else [(key, first, end)]


def commands(text):
    """The simple commands of a shell command: (words, whether its output is piped on or redirected with '>')."""
    # shortcut: a heredoc's body is lexed as commands, and one that does not lex counts nothing; parse heredocs
    # if builders' Bash calls are miscounted
    lex = shlex.shlex(text, posix=True, punctuation_chars="".join(OPS))
    lex.whitespace, lex.whitespace_split = " \t\r", True
    try:
        tokens = list(lex)
    except ValueError:
        return []
    found, words, out_on, target = [], [], False, False
    for tok in tokens + [";"]:
        if set(tok) <= OPS and ("<" in tok or ">" in tok):
            fd = words.pop() if ">" in tok and words and words[-1].isdigit() else "1"
            out_on, target = out_on or (">" in tok and fd == "1"), True
        elif set(tok) <= OPS:
            if words:
                found.append((words, out_on or tok in ("|", "|&")))
            words, out_on, target = [], False, False
        elif target:
            target = False
        else:
            words = words + [tok]
    return found


def bare(words):
    """The words after leading VAR=value assignments and 'timeout N'."""
    if words and re.match(r"[A-Za-z_]\w*=", words[0]):
        return bare(words[1:])
    return bare(words[2:]) if words[:1] == ["timeout"] else words


def tested(words):
    """1 when the simple command runs tests, else 0."""
    run = bare(words)
    name, rest = (os.path.basename(run[0]), run[1:]) if run else ("", [])
    if name in ("python", "python3"):
        return int(any(rest[i:i + 2] in (["-m", "pytest"], ["-m", "unittest"]) for i in range(len(rest))))
    return int(name in ("pytest", "py.test", "phpunit") or [name, *rest[:1]] in RUNS or [name, *rest[:2]] == ["npm", "run", "test"])


def read_by(words):
    """(path, first, last or None for the file's last line) of each file a 'sed -n' range or a plain 'cat' prints."""
    if words[0] == "sed" and len(words) > 3 and words[1] == "-n":
        m = re.fullmatch(r"(\d+)(?:,(\d+|\$))?p", words[2])
        last = None if not m or m.group(2) == "$" else int(m.group(2) or m.group(1))
        return [(p, int(m.group(1)), last) for p in words[3:]] if m else []
    if words[0] == "cat" and not any(w.startswith("-") for w in words[1:]):
        return [(p, 1, None) for p in words[1:]]
    return []


def record(c, what, pair, res, *flags):
    """build-check.py record --live: its [check-] lines go to stderr as it writes them; the result keeps the rest."""
    stage = what not in ("review", "prepare", "revise")
    line = res.get("line", "")
    why = "" if stage else line if what != "review" or line.startswith("Verdict:") else ""
    cmd = [sys.executable, os.path.join(HERE, "build-check.py"), "record", c.pdir, what, "--tool", "claude-code",
           "--model", pair["model"], "--effort", pair["effort"], "--exit", res["exit"], "--tokens", res["tokens"],
           "--cost", res["cost"], "--cap", pair["cap_usd"], *(["--premium"] if pair["premium"] else []), *flags,
           *(["--feedback", res["feedback"]] if "feedback" in res else []), *(["--why", why] if why else []),
           *(x for k in ("beyond_pack", "test_runs", "output_tokens", "model_seconds") if k in res for x in (f"--{k.replace('_', '-')}", res[k])),
           "--started", res["started"], "--seconds", res["seconds"],
           *(["--reuse", os.path.join(res["folder"], "checks.json")] if "folder" in res else []),
           "--repo", c.top, "--live"]
    # bytes, not text=True: universal newlines would split a check's '\r' progress into lines without [check-
    with subprocess.Popen([str(x) for x in cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        kept, checking = [], False
        for line in (raw.decode() for raw in p.stderr):
            if line.startswith("[check-"):
                if not checking:  # only record knows whether checks run (not after a failed build or outside paths)
                    say(f"stage {what}: checks")
                    checking = True
                print(line, end="", file=sys.stderr, flush=True)
            else:
                kept.append(line)
        out = p.stdout.read().decode()  # one JSON line, written after the checks
    if stage and p.returncode in (0, 1, 3, 4):
        logged = json.loads(last(out))
        say(f"stage {what}: {logged['result']}" + (f", outside: {', '.join(logged['outside'])}" if logged["outside"] else ""))
    return subprocess.CompletedProcess(p.args, p.returncode, out, "".join(kept))


def reject(c, sid, why):
    must(py("build-check.py", "reject", c.pdir, sid, why), "reject")
    say(f"stage {sid}: rejected: {why}")


def stage_pair(c, brief, *steps):
    """The stage's routed pair, from its brief's scores and the premium spend."""
    spent = must(py("build-check.py", "spend", c.pdir), "spend").stdout.strip()
    return route(c, "--scores", scores_of(brief), "--premium-spent", spent, *steps)


def scores_of(brief):
    return "".join(f"{k}{brief['model_basis'][k]}" for k in plan_check.MEASURES)


def set_findings(c, findings):
    path = os.path.join(c.pdir, "phase.json")
    build_check.save(path, build_check.with_record(plan_check.read_json(path), findings=findings))


def entry_key(x):
    """(pass, round, index) of a findings record entry; one without pass is conformance round 1."""
    return x.get("pass", "conformance"), x.get("round", 1), x["index"]


def mark(c, keys, status):
    """Give the findings at KEYS, each (pass, round, index), a new status in phase.json's record."""
    old = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["record"]["findings"]
    set_findings(c, [{**x, "status": status} if entry_key(x) in keys else x for x in old])


def step(name, stage, fn, *args):
    """Run one step; a halt in it is reported at that step and stage."""
    try:
        return fn(*args)
    except Halt as h:
        raise Halt(h.reason, h.detail, name, stage) from None


# ---- steps. A step that cannot go on raises Halt.

def run_plan_check(c):
    number = next(ph["phase"] for ph in plan_check.read_json(os.path.join(c.plan_dir, "plan.json"))["phases"]
                  if ph["dir"] == os.path.basename(c.pdir))
    return py("plan-check.py", c.plan_dir, "--repo", c.top, "--phase", number)


def check_plan(c):
    r = run_plan_check(c)
    if r.returncode:
        raise Halt("revise-failed", (r.stdout + r.stderr).strip())


def context_pack(c, sids, function_context=False):
    """The context pack of those stages, its diff since the phase's start commit."""
    base = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["record"]["start_commit"]
    return plan_check.pack(c.plan_dir, sids, c.top, base, function_context=function_context) + handoffs(c)


HANDOFF_CAP, HANDOFFS_CAP = 50, 300


def keep_handoff(res, failed=False):
    """Keep the report's Handoff section as handoff.md in the call's folder; a report without one keeps none."""
    path = os.path.join(res["folder"], "report.md")
    lines = open(path).read().rstrip().splitlines() if os.path.isfile(path) else []
    marks = [i for i, x in enumerate(lines) if x.strip() == "**Handoff**"]
    if not marks:
        return
    body = "\n".join(x for x in lines[marks[0] + 1:] if not PROCESS.match(x)).rstrip().splitlines()
    end = len(body) - 1 if body and re.match(r"(Result|Verdict):", body[-1]) else len(body)
    section = "\n".join(body[:end]).strip("\n").splitlines()
    cut = len(section) - HANDOFF_CAP
    label = os.path.basename(res["folder"]).split("-", 1)[1] + (" (failed try)" if failed else "")
    kept = [f"Handoff from {label}:", *section[:HANDOFF_CAP], *([f"({cut} more lines cut)"] if cut > 0 else [])]
    with open(os.path.join(res["folder"], "handoff.md"), "w") as f:
        f.write("\n".join(kept) + "\n")


def call_order(path):
    """Sort key of a handoff.md: its work folder (a UTC start), then its call folder's number."""
    folder = os.path.dirname(path)
    name = os.path.basename(folder)
    return os.path.basename(os.path.dirname(folder)), len(name.split("-")[0]), name


def call_files(works, name):
    """The file NAME of every call folder in WORKS that has one, in call order."""
    return sorted((os.path.join(w, n, name) for w in works if os.path.isdir(w) for n in os.listdir(w)
                   if os.path.isfile(os.path.join(w, n, name))), key=call_order)


def run_folders(c, phase_dir):
    runs = os.path.join(c.plan_dir, "runs", phase_dir)
    return [os.path.join(runs, w) for w in os.listdir(runs)] if os.path.isdir(runs) else []


def handoffs(c):
    """The earlier handoffs for a call's inputs: its dependencies' from their last review on, then the phase's own."""
    phases = plan_check.read_json(os.path.join(c.plan_dir, "plan.json"))["phases"]
    dirs = {p["phase"]: p["dir"] for p in phases}
    mine = next(p for p in phases if p["dir"] == os.path.basename(c.pdir))
    others = []
    for d in mine["depends_on"]:
        paths = call_files(run_folders(c, dirs[d]), "handoff.md")
        reviews = [i for i, p in enumerate(paths) if os.path.basename(os.path.dirname(p)).endswith("-review")]
        others += paths[reviews[-1] if reviews else 0:]
    works = run_folders(c, os.path.basename(c.pdir))
    own = call_files(works if c.work in works else [*works, c.work], "handoff.md")
    texts = [open(p).read().rstrip("\n") for p in sorted(others, key=call_order) + own]
    sizes = [len(t.splitlines()) for t in texts]
    # the oldest of other phases go first, as they come first
    dropped = next(i for i in range(len(texts) + 1) if sum(sizes[i:]) <= HANDOFFS_CAP)
    note = [f"({dropped} earlier handoffs dropped to keep them under {HANDOFFS_CAP} lines)"] if dropped else []
    return "\n\nHandoffs from earlier sessions:\n\n" + "\n\n".join(note + texts[dropped:]) if texts else ""


def revise(c, problem, what="revise", sid=None, pair=None):
    """Run the reviser on the phase and check its plan: 'revised' or 'unchanged'.

    WHAT is 'prepare' for the run before any stage, 'revise' for one after the stage SID failed; PAIR is the
    top pair unless given."""
    pair = pair or route(c, "--scores", "J0R0C0K0P0V0S0", "--review")
    scoped = ["- Stage packet:", "", plan_check.packet(c.plan_dir, sid), context_pack(c, [sid])] if sid else \
        ["", context_pack(c, sorted(read_stages(c.pdir)))]
    inputs = [f"- Phase folder: `{c.pdir}`", f"- Problem: {problem}", c.instructions,
              f"- The plugin's guides (absolute paths): `{os.path.join(SKILLS, 'plan-in-phases')}` holds "
              f"revising.md and the field guides; plan-check.py is `{os.path.join(HERE, 'plan-check.py')}`; "
              f"the repository is `{c.top}`", *scoped]
    res = call(c, what, REVISE_GUIDE, inputs, pair, False, what)
    keep_handoff(res)
    if res["exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])
    must(record(c, what, pair, res), "record")
    word = re.fullmatch(r"Result: (revised|unchanged)", res["line"])
    if not word:  # an escalate line, or none
        raise Halt("escalated", res["line"] or "the reviser's report has no result line")
    check_plan(c)
    return word.group(1)


def prepare_reason(c, stages):
    """Why the phase needs prepare, or None when nothing it would check changed since planning."""
    brief = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["brief"]
    if any(a["status"] == "open" for a in brief["assumptions"]):
        return "an open assumption"
    if any("at build:" in n for n in brief["notes"]):
        return "a build-time review note"
    first = plan_check.read_json(os.path.join(c.plan_dir, "plan.json"))["phases"][0]["dir"]
    start = plan_check.read_json(os.path.join(c.plan_dir, first, "phase.json"))["record"].get("start_commit")
    if not start:
        return "no plan start"
    paths = sorted({f["path"] for s in stages.values() for f in s["brief"]["files"]}
                   | {x["where"].strip().strip("`").split(":")[0]
                      for s in stages.values() for x in s["brief"]["context"]["code_read"]})
    diff = sh("git", "-C", c.top, "diff", "--name-only", start, "HEAD", "--", *paths)
    if diff.returncode:
        return "git diff failed: " + last(diff.stdout + diff.stderr)
    if diff.stdout.strip():
        return "changed since planning: " + ", ".join(diff.stdout.split())
    if run_plan_check(c).returncode:
        return "plan-check failed"
    return None


def pre_phase(c, stages):
    """Start a phase and prepare it if not yet prepared and something changed since planning;
    check the plan while no stage has an attempt."""
    started = py("build-check.py", "start", c.pdir, "--repo", c.top)  # every run: a resume adds new user edits
    if started.returncode == 5:
        raise Halt("brief-changed", started.stdout.strip())
    if started.returncode:
        raise Halt("revise-failed", (started.stdout + started.stderr).strip())
    runs = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["record"].get("runs", [])
    attempted = any(s["record"].get("attempts") for s in stages.values())
    if not prepared(runs) and not attempted:
        current = py("select-models.py", "check", os.path.join(c.plan_dir, "models.md"), *c.profiles)
        if current.returncode:
            raise Halt("models-stale", last(current.stdout + current.stderr))
        why = prepare_reason(c, stages)
        if why is None:
            say("prepare: skipped (nothing changed since planning)")
            return
        say(f"prepare: {why}")
        revise(c, "none", "prepare")
    elif not attempted:
        check_plan(c)


def prepared(runs):
    # a stalled prepare is not one; older records name it "revise"
    return any(x["stage"] in ("prepare", "revise") and x["exit"] not in (7, 10) for x in runs)


def read_stages(pdir):
    return {n[:-5]: plan_check.read_json(os.path.join(pdir, n)) for n in plan_check.stage_files(pdir)}


def failed(c, sid, times, unchanged, why, high=(), practiced=0):
    """A stage that cannot be built on its revision: clean the tree and revise the phase for it.

    An unchanged answer halts with the reason UNCHANGED, or with None is a 'retry' down the ladder. HIGH, the
    latest attempt's high measured findings, takes the practice route instead."""
    restore(c)
    if high:
        return practice_failed(c, sid, practiced, [practice_line(f) for f in high])
    if times >= MAX_REVISIONS:
        raise Halt("revise-capped", f"stage {sid} was revised {times} times for failures in this run; then: {why}")
    say(f"stage {sid}: revising: {why}")
    if revise(c, f"stage {sid}: {why}", "revise", sid) == "unchanged":
        if unchanged is None:
            return "retry"
        raise Halt(unchanged, why)
    return "revised"


def practice_line(f):
    base = re.search(r"\bwas \d+", f["detail"])
    return finding_line(f) + "; base: " + (base.group(0) if base else "within the limit" if f["edited"] else "new code")


def premium_pair(c):
    """The top+ pair when a stage's second practice revision may take it, else None: premium_reviser is on, the
    phase's premium spend is under budget and no revise of the phase ran on that pair."""
    if not practice_settings.load_settings(c.top, c.plan_dir)["premium_reviser"]:
        return None
    pair = route(c, "--scores", TOP_PLUS, "--review")
    spent = float(must(py("build-check.py", "spend", c.pdir), "spend").stdout)
    runs = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["record"].get("runs", [])
    used = any(x["stage"] == "revise" and (x["model"], x["effort"]) == (pair["model"], pair["effort"]) for x in runs)
    return pair if spent < select_models.PREMIUM_BUDGET_USD and not used else None


def practice_failed(c, sid, practiced, lines):
    """Revise the phase for the stage's measured findings, LINES: 'practiced', or a practice-unresolved halt when
    the reviser answers unchanged or escalates, or the stage had MAX_REVISIONS practice revisions in this run."""
    listed = "\n".join(lines)
    if practiced >= MAX_REVISIONS:
        raise Halt("practice-unresolved", f"stage {sid} was revised {practiced} times for its findings:\n{listed}")
    say(f"stage {sid}: revising for its measured findings")
    pair = premium_pair(c) if practiced == 1 else None
    try:
        word = revise(c, f"practice: stage {sid}\n{listed}\n{PRACTICE_CAUSES}", "revise", sid, pair)
    except Halt as h:
        if h.reason != "escalated":
            raise
        raise Halt("practice-unresolved", f"stage {sid}: the reviser escalated: {h.detail}\n{listed}") from None
    if word == "unchanged":
        raise Halt("practice-unresolved", f"stage {sid}: the reviser changed nothing for:\n{listed}")
    return "practiced"


def high_of(attempt):
    return [f for f in attempt.get("measured", []) if f["level"] == "high"]


def practice_now(brief, tried, high):
    """Whether the reviser takes the stage before the rest of its ladder: a second failure on a size kind, or an
    orphan defined outside the stage's files."""
    sized = sum(any(f["kind"] in SIZE_KINDS for f in high_of(x)) for x in tried)
    paths = {f["path"] for f in brief["files"]}
    return sized >= 2 or any(f["kind"] == "orphan" and f["file"] not in paths for f in high)


def check_command(c, sid):
    """The inputs' line naming the command that runs the stage's checks, which record reuses when it passed."""
    return f"- Check command: `python3 {os.path.join(HERE, 'build-check.py')} checks {c.pdir} {sid}`"


def build(c, sid, s, times, practiced):
    """One step on a stage, read from its record: a build ('built' or 'retry'), or a revision ('revised', or
    'practiced' for its measured findings)."""
    brief, rec = s["brief"], s["record"]
    if brief.get("session_only"):
        raise Halt("session-only", f"stage {sid} is built in the session")
    tried = [x for x in rec.get("attempts", []) if x["revision"] == brief["revision"]]
    up = sum(x["result"] in ("failed", "rejected") for x in tried)
    down = sum(x["result"] == "stopped" for x in tried)
    high = high_of(tried[-1]) if tried else []
    if up and down:
        return failed(c, sid, times, "revise-capped", "its builds both failed and reached their budget", high,
                      practiced)
    if practice_now(brief, tried, high):
        return failed(c, sid, times, None, "measured", high, practiced)
    pair = stage_pair(c, brief, *(["--up", up] if up else ["--down", down] if down else []))
    # a ladder moved fewer steps than asked lands on a pair already tried, so can-try covers that too
    if must(py("build-check.py", "can-try", c.pdir, sid, pair["model"], pair["effort"]), "can-try", (0, 1)).returncode:
        return failed(c, sid, times, "revise-capped",
                      f"every model pair of its ladder was tried; the last attempt: {tried[-1]['why'] if tried else ''}",
                      high, practiced)
    fix = bool(rec.get("commit"))  # reopened: rebuilt against the new brief as a fix
    earlier = [f"- Earlier commit: `{rec['commit']}` built this stage from an earlier brief; rebuild it "
               "against the brief in the packet"] if fix else []
    previous = high_of(rec["attempts"][-1]) if rec.get("attempts") else []
    inputs = [c.instructions, "- Anything else the brief links to: none", *earlier, *previous_lines(previous),
              check_command(c, sid), "- Stage packet:", "", plan_check.packet(c.plan_dir, sid), context_pack(c, [sid])]
    say(f"stage {sid}: build")
    res = call(c, f"build-{sid}", STAGE_BUILDER, inputs, pair, True, sid, *(["--fix"] if fix else []))
    logged = record(c, sid, pair, res, *(["--fix"] if fix else []))
    if logged.returncode == 4:
        raise Halt("build-error", res["stderr"])
    accepted = must(logged, "record", (0, 1, 3)).returncode == 0
    stopped = re.match(r"Result: stopped:?\s*(.*)", res["line"])
    done = commit(c, sid) if accepted and not stopped and not res["edited"] else None
    keep_handoff(res, not done or bool(done.returncode))
    if stopped or (accepted and res["edited"]):
        why = "edited the plan" if not stopped else stopped.group(1) or "the builder stopped"
        if accepted:
            reject(c, sid, why)
        made = high_of(json.loads(last(logged.stdout))) if stopped else []
        return failed(c, sid, times, "builder-stopped", why, made, practiced) if stopped else "retry"
    if accepted:
        if done.returncode:  # reject it first, so a rerun builds the stage again
            reject(c, sid, f"commit: {last(done.stderr) or last(done.stdout)}")
        must(done, "commit")
        return "built"
    if logged.returncode == 3 and not down:  # the revision's first budget stop: the reviser may split the stage
        return failed(c, sid, times, None, "its build reached its budget")
    restore(c, json.loads(last(logged.stdout))["outside"])
    return "retry"


def shelve_review(c, passes=("conformance", *PRACTICE_PASSES)):
    """Put the review files of PASSES aside and drop their findings entries, so they review the phase again."""
    present = [n for (p, _), n in build_check.REVIEW_FILES.items()
               if p in passes and os.path.isfile(os.path.join(c.pdir, n))]
    if present:
        # the highest number so far, so a shelving that lacked some file never overwrites an older one
        n = 1 + max((int(m.group(1)) for m in (re.fullmatch(r"review(?:-[a-z0-9]+)*-(\d+)\.json", x)
                                               for x in os.listdir(c.pdir)) if m), default=0)
        for name in present:
            os.rename(os.path.join(c.pdir, name), os.path.join(c.pdir, f"{name[:-5]}-{n}.json"))
        old = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["record"].get("findings", [])
        set_findings(c, [x for x in old if entry_key(x)[0] not in passes])


def stage_loop(c, restarted=None):
    """Build the stages not done, in build order; RESTARTED, the stage a review finding's revision reopened, counts
    that practice revision, and the rebuild keeps the review files the restart did not shelve."""
    revisions = {(restarted, "practiced"): 1} if restarted else {}
    while True:
        stages = read_stages(c.pdir)
        todo = [sid for sid in plan_check.build_order(stages) if plan_check.stage_status(stages[sid]) != "done"]
        if not todo:
            return
        sid = todo[0]
        if not restarted:
            shelve_review(c)
        try:
            result = build(c, sid, stages[sid], revisions.get((sid, "revised"), 0),
                           revisions.get((sid, "practiced"), 0))
        except Halt as h:
            restore(c)  # a rerun starts from a clean tree
            raise Halt(h.reason, h.detail, "build", sid) from None
        revisions = {**revisions, (sid, result): revisions.get((sid, result), 0) + 1}


def run_suite(c, when):
    """Run build.json's suite from the repository root and record it: (its entry, the last 60 lines of its output)."""
    tag = "[suite]"
    print(f"{tag} $ {c.suite}", file=sys.stderr, flush=True)
    started, begun = build_check.utc_now(), time.monotonic()
    with subprocess.Popen(["sh", "-c", c.suite], cwd=c.top, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as p:
        lines = []
        for raw in p.stdout:
            line = raw.decode(errors="replace").rstrip("\r\n")
            print(f"{tag} {line}", file=sys.stderr, flush=True)
            lines = [*lines[-59:], line]
    print(f"{tag} exit {p.returncode}", file=sys.stderr, flush=True)
    entry = {"started": started, "seconds": round(time.monotonic() - begun), "exit": p.returncode,
             "head": sh("git", "-C", c.top, "rev-parse", "HEAD").stdout.strip(), "when": when}
    path = os.path.join(c.pdir, "phase.json")
    pj = plan_check.read_json(path)
    build_check.save(path, build_check.with_record(pj, suite=[*pj["record"].get("suite", []), entry]))
    say("suite: " + ("passed" if not p.returncode else f"failed, exit {p.returncode}"))
    return entry, lines


def suite_result(entry, lines):
    if not entry["exit"]:
        return f"Suite: passed in {entry['seconds']}s"
    return "\n".join([f"Suite: failed, exit {entry['exit']}; the end of its output:", "", "```", *lines, "```"])


def passed_on_head(c):
    """phase.json's last suite entry when it passed on the current HEAD, else None."""
    ran = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["record"].get("suite", [])
    head = sh("git", "-C", c.top, "rev-parse", "HEAD").stdout.strip()
    return ran[-1] if ran and not ran[-1]["exit"] and ran[-1]["head"] == head else None


def review_suite(c):
    """The suite's result for the review: a passing run on this commit is reused, otherwise the suite runs."""
    entry = passed_on_head(c)
    if entry:
        say("suite: reused")
        return suite_result(entry, [])
    return suite_result(*run_suite(c, "review"))


def conformance_inputs(c, stages, rec, path):
    """(pair, inputs) of the conformance pass: the suite runs (or is reused) first; top, or top+ for the hardest phases."""
    suite = review_suite(c) if c.suite else "Suite: none"
    unchecked = [sid for sid, s in stages.items() if not s["brief"]["checks"]]
    named = {part for s in stages.values() for part in (s["brief"].get("kind") or "").split("+") if part}
    kinds = [k for k in plan_check.LEVELS if k in named]
    # the phase's hardest stage decides between top and top+
    hardest = max((s["brief"]["model_basis"] for s in stages.values()),
                  key=lambda mb: (plan_check.hardest(mb), plan_check.tier(mb)[0]))
    pair = route(c, "--scores", scores_of({"model_basis": hardest}), "--review")
    inputs = [f"- Phase folder: `{c.pdir}`",
              f"- Diff of the phase: `git diff --function-context {rec['start_commit']}`",
              "- Edits that were present before the phase and are not part of it: "
              + (", ".join(f"`{p}`" for p in rec["preexisting"]) or "none"),
              c.instructions, f"- Review file to write: `{path}`",
              "- Stages with no check commands, which only this review checks: " + (", ".join(unchecked) or "none"),
              "- Stage kinds in this phase: " + (", ".join(kinds) or "none"), f"- {suite}", "",
              context_pack(c, sorted(stages), function_context=True)]
    return pair, inputs


def phase_measure(c, stages, rec, kind):
    """(findings of practice pass KIND, paths not measured): measure() of the phase's brief files from the start
    commit."""
    plan_rel = os.path.relpath(os.path.realpath(c.plan_dir), c.top)
    briefs = [s["brief"] for s in stages.values()]
    paths = list(dict.fromkeys(f["path"] for b in briefs for f in b["files"] if f["path"] not in rec["preexisting"]
                               and not (f["path"] + "/").startswith(plan_rel + "/")))
    existing = plan_check.read_json(os.path.join(c.plan_dir, "plan.json"))["existing"]
    scopes = [build_check.measurer.stage_scope(b, existing) for b in briefs]
    scope = {"allow": sum((s["allow"] for s in scopes), []),
             "contract_paths": sorted(set(sum((s["contract_paths"] for s in scopes), [])))}
    result = build_check.measurer.measure(c.top, rec["start_commit"], paths,
                                          practice_settings.load_settings(c.top, c.plan_dir), scope)
    return ([f for f in result["findings"] if (f["kind"] in STRUCTURE_MEASURED) == (kind == "structure")],
            result["not_measured"])


def finding_line(f):
    return (f"  - {f['level']} {f['kind']} {f['file']}:{f['line']} {f['name']} {f['metric']} "
            f"{f['value']}/{f['limit']}: {f['detail']}")


def previous_lines(high):
    """The builder's input naming the previous attempt's HIGH measured findings, or none."""
    return ["- Previous attempt measured:", *map(finding_line, high)] if high else []


def measured(c, stages, rec, kind):
    """The Measured input of practice pass KIND."""
    mine, unmeasured = phase_measure(c, stages, rec, kind)
    listed = [finding_line(f) for f in mine]
    return ["- Measured:" + ("" if listed else " none"), *listed,
            "- Not measured: " + (", ".join(unmeasured) or "none")]


def reuse_lines(c):
    """The Reuse input: every `Reuse:` line of the phase's call reports, in call order."""
    works = run_folders(c, os.path.basename(c.pdir))
    reports = call_files(works if c.work in works else [*works, c.work], "report.md")
    found = sum((re.findall(r"^Reuse: .*$", open(p).read(), re.MULTILINE) for p in reports), [])
    return ["- Reuse lines:" + ("" if found else " none"), *(f"  - {x}" for x in found)]


def practice_inputs(c, stages, rec, path, kind, rnd):
    """(pair, inputs) of a practice pass, on the middle pair."""
    inputs = [f"- Phase folder: `{c.pdir}`",
              f"- Diff of the phase: `git diff --function-context {rec['start_commit']}`",
              c.instructions, f"- Round: {rnd}", *measured(c, stages, rec, kind),
              *(reuse_lines(c) if kind == "reuse" else []), f"- Review file to write: `{path}`", "",
              context_pack(c, sorted(stages), function_context=True)]
    return route(c, "--scores", MIDDLE_SCORES), inputs


def review(c, stages, kind, rnd):
    """Run one review pass, which writes its review file."""
    name = build_check.REVIEW_FILES[(kind, rnd)]
    path = os.path.join(c.pdir, name)
    rec = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["record"]
    pair, inputs = (conformance_inputs(c, stages, rec, path) if kind == "conformance"
                    else practice_inputs(c, stages, rec, path, kind, rnd))
    # the conformance file's label stays "review", by which handoffs find a phase's review
    res = call(c, name[:-5], GUIDES[kind], inputs, pair, False, "review")
    keep_handoff(res)
    if res["exit"] and os.path.isfile(path):
        os.remove(path)  # a review cut short is not a review; the rerun reviews again
    if res["exit"] not in (0, 8):
        raise Halt("build-error", res["stderr"])
    must(record(c, "review", pair, res), "record")
    if res["exit"] == 8:
        raise Halt("review-capped", f"the {name[:-5]} call reached its cost cap")


def load_review(c, name):
    """The findings of review file NAME, checked against its schema and the practice finding rules."""
    path = os.path.join(c.pdir, name)
    if not os.path.isfile(path):
        raise Halt("review-invalid", f"the review wrote no {name}")
    doc, problems = build_check.load_review(path)
    if problems:
        raise Halt("review-invalid", "; ".join(f"{p['where']}: {p['msg']}" for p in problems))
    return doc["findings"]


def table_action(m):
    """The decision table's action for measured finding M: high, medium, growth and low on edited code are fixed."""
    if m["kind"] == "unreferenced":
        return "remove"
    return "note" if m["level"] == "low" and m["kind"] != "growth" and not m["edited"] else "fix"


def driver_findings(c, stages, kind, reviewed):
    """Practice pass KIND's measured findings as review findings by the decision table, ordered by file, line and
    kind; a REVIEWED mismeasured entry with the same file, line and kind drops one, a brief's provides drops an
    unreferenced one, and candidates are the reviewer's to rule on."""
    rec = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["record"]
    wrong = {(f["file"], f["line"], f.get("kind")) for f in reviewed if f["action"] == "mismeasured"}
    provided = {p["name"] for s in stages.values() for p in s["brief"]["provides"]}
    later = list(reversed(plan_check.build_order(stages)))
    kept = [m for m in phase_measure(c, stages, rec, kind)[0] if m["kind"] != "candidate"
            and (m["file"], m["line"], m["kind"]) not in wrong
            and not (m["kind"] == "unreferenced" and m["name"] in provided)]
    types = {k: t for t, ks in build_check.PRACTICE_KINDS.items() for k in ks}
    made = [{"type": types[m["kind"]], "severity": "blocking" if m["level"] == "high" else "should-fix",
             # several stages may edit the path: the last of them built it as it is now
             "stage": next((sid for sid in later if m["file"] in (f["path"] for f in stages[sid]["brief"]["files"])),
                           "phase"),
             "file": m["file"], "line": m["line"], "action": table_action(m), "kind": m["kind"], "level": m["level"],
             "evidence": f"{m['level']} {m['kind']} {m['name']} {m['metric']} {m['value']}/{m['limit']}: {m['detail']}",
             "by": "driver"} for m in kept]
    return sorted(made, key=lambda f: (f["file"], f["line"], f["kind"]))


def recorded(old, kind, rnd):
    """Whether the findings record OLD has an entry for pass KIND's round RND: its file was loaded before."""
    return any(entry_key(x)[:2] == (kind, rnd) for x in old)


def checked(c, kind, rnd, old):
    """The findings of pass KIND's round RND file, checked; only the driver writes `by`, so a conformance file or
    one the record OLD does not know has none."""
    name = build_check.REVIEW_FILES[(kind, rnd)]
    findings = load_review(c, name)
    if (kind == "conformance" or not recorded(old, kind, rnd)) and any("by" in f for f in findings):
        raise Halt("review-invalid", f"{name} has `by` entries: only the driver writes `by`")
    return findings


def ruled(c, stages, kind, rnd, old, findings):
    """The checked FINDINGS of pass KIND's round RND file; a practice file gets the driver's after the reviewer's,
    once: when the findings record OLD has no entry for that pass and round."""
    if kind == "conformance" or recorded(old, kind, rnd):
        return findings
    return findings + driver_findings(c, stages, kind, findings)


def commit(c, sid):
    done = py("build-check.py", "commit", c.pdir, sid, "--subject-suffix", c.subject_suffix, *c.trailers,
              "--repo", c.top)
    if done.returncode == 0:
        say(f"stage {sid}: committed {done.stdout.strip()}")
    return done


def fix_try(c, sid, pair, listed, high):
    """One fix build on PAIR, committed: (why it failed or '', its high measured findings); a failed one is undone.
    HIGH, the last try's high measured findings, are shown to it."""
    inputs = [c.instructions, "- Findings:", *listed, *previous_lines(high), check_command(c, sid),
              "- Stage packet:", "", plan_check.packet(c.plan_dir, sid), context_pack(c, [sid])]
    res = call(c, f"fix-{sid}", STAGE_BUILDER, inputs, pair, True, sid, "--fix")
    logged = must(record(c, sid, pair, res, "--fix"), "record", (0, 1, 3, 4))
    stopped = re.match(r"Result: stopped:?\s*(.*)", res["line"])
    why = ((stopped.group(1) or "the builder stopped") if stopped else "edited the plan" if res["edited"]
           else "" if logged.returncode == 0 else res["stderr"] if logged.returncode == 4 else last(logged.stdout))
    if not why and commit(c, sid).returncode:
        why = "the fix changed none of the stage's files"
    keep_handoff(res, bool(why))
    if not why:
        return "", []
    if logged.returncode == 0:
        reject(c, sid, why)
    restore(c)
    return why, [] if logged.returncode == 4 else high_of(json.loads(last(logged.stdout)))


def fix(c, sid, s, found, routed=False):
    """One fix build of the stage for all its FOUND findings, committed: None, or the problem lines for the reviser.

    When every finding is local the small pick is tried first, then the stage's pick. When ROUTED, a failure there
    with a practice finding or high measured findings goes by their kinds: a size kind to the reviser, another up
    the stage's ladder first, then to the reviser; else it halts fix-failed."""
    pairs = [stage_pair(c, s["brief"])]
    if all(f.get("size") == "local" for f in found):
        small = stage_pair(c, {"model_basis": dict.fromkeys(plan_check.MEASURES, 0)})
        if (small["model"], small["effort"]) != (pairs[0]["model"], pairs[0]["effort"]):
            pairs.insert(0, small)
    listed = [line for f in found for line in (
        f"  - `{f['type']}` at `{f['file']}:{f['line']}`", f"    - Evidence: {f['evidence']}",
        f"    - Action: {f['action']}")]
    why, high = "", []
    for pair in pairs:
        # rebuilt for each try, so a failed try's handoff reaches the next one
        why, high = fix_try(c, sid, pair, listed, high)
        if not why:
            return None
        if pair is not pairs[-1]:
            say(f"fix {sid}: {why}; again on the stage's pair")
    practiced = [f for f in found if f["type"] in build_check.PRACTICE_KINDS]
    kinds = {f["kind"] for f in [*practiced, *high]}
    if not (routed and kinds):
        raise Halt("fix-failed", "\n".join([f"{sid}: {why}", *(describe(f, "open") for f in found)]))
    climb = not kinds & set(SIZE_KINDS)
    below, up = pairs[-1], 1
    while climb:
        pair = stage_pair(c, s["brief"], "--up", up)
        # a ladder moved fewer steps than asked repeats its last pair: it is used up
        climb = (pair["model"], pair["effort"]) != (below["model"], below["effort"])
        # a pair the stage's build already took at this revision is passed over, not the end of the ladder
        if climb and not must(py("build-check.py", "can-try", c.pdir, sid, pair["model"], pair["effort"]),
                              "can-try", (0, 1)).returncode:
            say(f"fix {sid}: {why}; up the stage's ladder")
            why, high = fix_try(c, sid, pair, listed, high)
            if not why:
                return None
        below, up = pair, up + 1
    return [*map(practice_line, high),
            *(f"  - {f['level']} {f['kind']} {f['file']}:{f['line']}: {f['evidence']}" for f in practiced)]


def describe(f, status):
    return f"{status}: {f['action']} `{f['type']}` in {f['stage']} at {f['file']}:{f['line']}: {f['evidence']}"


def first_state(key, f):
    """A new finding's status: a mismeasured entry is never asked; a note is only reported, and so is anything in a
    practice pass's round 2 but a local fix or remove, as no round 3 follows; a driver finding counts as local."""
    if f["action"] == "mismeasured":
        return "mismeasured"
    local = f.get("size") == "local" or f.get("by") == "driver"
    late = key[0] != "conformance" and key[1] == 2 and not (local and f["action"] in ("remove", "fix"))
    return "noted" if f["action"] == "note" or late else "open"


def review_round(c, stages, rnd, passes):
    """Run round RND of PASSES not yet written, record their findings and fix the fix and remove ones;
    returns {(pass, round, index): finding}."""
    names = {p: build_check.REVIEW_FILES[(p, rnd)] for p in passes}
    for p, name in names.items():
        if not os.path.isfile(os.path.join(c.pdir, name)):
            say(f"{name[:-5]}: start")
            step("review", None, review, c, stages, p, rnd)
    old = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["record"].get("findings", [])
    # every file is checked and ruled before the driver writes into any, so a halt leaves none unrecorded
    reviewed = {p: step("review", None, checked, c, p, rnd, old) for p in names}
    loaded = {p: step("review", None, ruled, c, stages, p, rnd, old, fs) for p, fs in reviewed.items()}
    found = {(p, rnd, i): f for p, fs in loaded.items() for i, f in enumerate(fs)}
    say(f"review round {rnd}: {len(found)} findings")
    known = {entry_key(x): x["status"] for x in old}
    # asked on an earlier run: the session has handled them since
    states = {k: known.get(k, first_state(k, f)).replace("asked", "answered") for k, f in found.items()}
    entries = [x for x in old if entry_key(x) not in states] + [{"index": k[2], "status": x, "pass": k[0], "round": k[1]}
                                                                for k, x in states.items()]
    for p, name in names.items():
        if loaded[p] is not reviewed[p]:
            path = os.path.join(c.pdir, name)
            build_check.save(path, {**plan_check.read_json(path), "findings": loaded[p]})
    set_findings(c, sorted(entries, key=lambda x: (entry_key(x)[1], entry_key(x)[0], x["index"])))
    is_fix = lambda f: f["action"] in ("remove", "fix") and f["stage"] in stages
    to_fix = [k for k, f in found.items() if states[k] == "open" and is_fix(f)]
    # dict keeps each stage in the order of its first finding
    by_stage = {found[k]["stage"]: [j for j in to_fix if found[j]["stage"] == found[k]["stage"]] for k in to_fix}
    for sid, keys in by_stage.items():
        say(f"fix {sid}: findings {', '.join(f'{p} {i}' for p, _, i in keys)}")
        try:
            lines = fix(c, sid, stages[sid], [found[k] for k in keys], rnd == 1)
            if lines:
                restart(c, sid, keys, lines)
            else:
                mark(c, keys, "fixed")
        except Halt as h:
            restore(c)  # a rerun starts from a clean tree
            if rnd == 1 or h.reason != "fix-failed":
                raise Halt(h.reason, h.detail, "fix", sid) from None
            mark(c, keys, "noted")  # round 2 is the last: its failed fix is only reported
            say(f"fix {sid}: failed in round 2, noted")
    return found


class Restart(Exception):
    """A review finding's revision reopened the stage: the run builds it again, then reviews again."""

    def __init__(self, sid):
        super().__init__(sid)
        self.sid = sid


def restart(c, sid, keys, lines):
    """The reviser for the stage's failed fix of the findings at KEYS, its problem LINES; when it revises, shelve the
    passes that raised them and raise Restart. Once per phase: after that the findings are only noted."""
    path = os.path.join(c.pdir, "phase.json")
    if plan_check.read_json(path)["record"].get("review_restarts", 0):
        mark(c, keys, "noted")
        say(f"fix {sid}: failed, the review was restarted once already: noted")
        return
    practice_failed(c, sid, 0, lines)
    shelve_review(c, {k[0] for k in keys})
    build_check.save(path, build_check.with_record(plan_check.read_json(path), review_restarts=1))
    raise Restart(sid)


def review_and_fix(c):
    """With every stage committed: review in three passes, fix what they say to fix, review again the practice
    passes that had findings, ask the rest; returns when all is settled."""
    stages = read_stages(c.pdir)
    try:
        first = review_round(c, stages, 1, ("conformance", *PRACTICE_PASSES))
    except Restart as r:
        stage_loop(c, r.sid)
        return review_and_fix(c)
    again = [p for p in PRACTICE_PASSES if any(k[0] == p for k in first)]
    found = {**first, **(review_round(c, stages, 2, again) if again else {})}
    # a failing suite no fix repaired must not let the phase finish
    if c.suite and not passed_on_head(c):
        say("suite: after fixes")
        entry, lines = run_suite(c, "fixes")
        if entry["exit"]:
            raise Halt("suite-failed", suite_result(entry, lines), "review")
    marks = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["record"]["findings"]
    # no round 3 follows a practice pass's round 2, so what it left open is only reported
    mark(c, [entry_key(x) for x in marks if x["status"] == "open" and entry_key(x)[0] in again], "noted")
    ask = [entry_key(x) for x in marks if x["status"] == "open" and entry_key(x)[0] not in again]
    if ask:
        mark(c, ask, "asked")
        say(f"review: asked {len(ask)} findings")
        gap = any(found[k]["action"] == "plan-gap" for k in ask)
        raise Halt("plan-gap" if gap else "question", "\n".join(describe(found[k], "asked") for k in ask), "review")


def finish(c):
    must(py("build-check.py", "finish", c.pdir, *c.trailers, "--repo", c.top), "finish")


def report(c, halt):
    """The report's lines, read from the phase's files."""
    listed = lambda items: [f"- {x}" for x in items] or ["none"]
    rec = plan_check.read_json(os.path.join(c.pdir, "phase.json"))["record"]
    marks = rec.get("findings", [])
    # the record has findings only for review files that passed their checks; each entry is read from its own
    names = {build_check.REVIEW_FILES[entry_key(x)[:2]] for x in marks}
    files = {n: plan_check.read_json(os.path.join(c.pdir, n))["findings"] for n in names}
    lines = [f"Phase {os.path.basename(c.pdir)}", "Stages:"]
    lines += listed(f"{sid}: {plan_check.stage_status(s)}" for sid, s in read_stages(c.pdir).items())
    lines += ["Review findings:"] + listed(describe(files[build_check.REVIEW_FILES[entry_key(x)[:2]]][x["index"]],
                                                    x["status"]) for x in marks)
    if halt:
        lines += [f"Halt: {halt['reason']} at {halt['step']}" + (f" {halt['stage']}" if halt["stage"] else ""),
                  f"  {halt['detail']}", f"  Next: {halt['next']}"]
    else:
        lines += ["Halt: none"]
    stats = [] if halt else ["", subprocess.run(["sh", os.path.join(HERE, "stage-stats.sh"), f"{rec['start_commit']}..HEAD"],
                                                cwd=c.top, capture_output=True, text=True).stdout]
    prep = "run" if prepared(rec.get("runs", [])) else \
        "not run (halted)" if halt and halt["step"] == "prepare" else "skipped (nothing changed since planning)"
    return lines + [f"Prepare: {prep}", "Codex: off (driver version 1)", time_line(rec, read_stages(c.pdir)),
                    reads_line(rec, read_stages(c.pdir))] + stats


def time_line(rec, stages):
    """'Time: builds 3m 2s, ...' summed from the records; an entry recorded without times counts as unknown."""
    attempts = [x for s in stages.values() for x in build_check.attempts_of(s)]
    runs = rec.get("runs", [])
    # (step, entries, seconds key); an attempt timed by its call without check_seconds ran no checks
    steps = [("builds", [x for x in attempts if not x["fix"]], "seconds"),
             ("fixes", [x for x in attempts if x["fix"]], "seconds"),
             ("checks", [x for x in attempts if "check_seconds" in x or "seconds" not in x], "check_seconds"),
             ("suite", rec.get("suite", []), "seconds"),
             *((w, [x for x in runs if x["stage"] == w], "seconds") for w in ("prepare", "revise", "review"))]
    parts = []
    for name, entries, key in steps:
        if entries:
            total = sum(x.get(key, 0) for x in entries)
            unknown = sum(key not in x for x in entries)
            parts.append(f"{name} {total // 60}m {total % 60}s" + (f" ({unknown} unknown)" if unknown else ""))
    timed = [x for x in attempts + runs if "model_seconds" in x and "output_tokens" in x]
    if timed:  # the model's own time, out of the calls' wall time above
        total, out = sum(x["model_seconds"] for x in timed), sum(x["output_tokens"] for x in timed)
        parts.append(f"model {total // 60}m {total % 60}s" + (f" at {out // max(total, 1)} output tokens/s"))
    return "Time: " + (", ".join(parts) or "none")


def reads_line(rec, stages):
    """'Reads: N lines beyond the pack, M test runs in K calls' summed from the attempts and runs recorded with them."""
    entries = [x for s in stages.values() for x in build_check.attempts_of(s)] + rec.get("runs", [])
    known = [x for x in entries if "beyond_pack" in x and "test_runs" in x]
    unknown = len(entries) - len(known)
    return "Reads: " + (f"{sum(x['beyond_pack'] for x in known)} lines beyond the pack, "
                        f"{sum(x['test_runs'] for x in known)} test runs in {len(known)} calls"
                        + (f" ({unknown} unknown)" if unknown else "") if entries else "none")


def ignore_runs(runs):
    os.makedirs(runs, exist_ok=True)
    if not os.path.exists(os.path.join(runs, ".gitignore")):
        with open(os.path.join(runs, ".gitignore"), "w") as f:
            f.write("*\n")


def open_feed(work):
    """Copy stderr to WORK's feed.log, then say the work folder and the snapshot's commit if this is one."""
    sys.stderr = Tee(sys.stderr, open(os.path.join(work, "feed.log"), "a"))
    say(f"work: {work}")
    if SNAPSHOT:
        say(f"plugin: repo at {os.path.basename(SNAPSHOT).removeprefix('plugin-')}")


def is_plugin(top, commit, path):
    """Whether PATH at COMMIT is the phased-delivery plugin's plugin.json."""
    if not re.search(r"(^|/)\.claude-plugin/plugin\.json$", path):
        return False
    try:
        data = json.loads(sh("git", "-C", top, "show", f"{commit}:{path}").stdout)
    except ValueError:  # another plugin's broken manifest is not ours
        return False
    return isinstance(data, dict) and data.get("name") == "phased-delivery"


def extract(top, tree, runs, dest):
    """Extract git TREE into DEST, under RUNS, which git ignores first."""
    ignore_runs(runs)
    out = subprocess.run(["git", "-C", top, "archive", "--format=tar", tree], capture_output=True)
    if out.returncode:
        print(f"run-phase.py: git archive {tree}: {out.stderr.decode().strip()}", file=sys.stderr)
        sys.exit(2)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    part = tempfile.mkdtemp(prefix=os.path.basename(dest) + ".", dir=os.path.dirname(dest))
    with tarfile.open(fileobj=io.BytesIO(out.stdout)) as tar:
        tar.extractall(part, filter="data")
    os.rename(part, dest)  # whole or absent, so an interrupted extract is never reused


def reexec_repo_plugin(a):
    """When the repo tracks the phased-delivery plugin, re-execute its run-phase.py as of the phase's start commit
    (HEAD before the phase starts), extracted under the phase's runs folder; otherwise return."""
    pdir = os.path.realpath(a.phase_dir)
    top = build_check.toplevel(a.repo)
    commit = plan_check.read_json(os.path.join(pdir, "phase.json"))["record"].get("start_commit") or "HEAD"
    tracked = sh("git", "-C", top, "ls-tree", "-r", "--name-only", commit).stdout.splitlines()
    found = [p for p in tracked if is_plugin(top, commit, p)]
    if not found:
        return
    short = sh("git", "-C", top, "rev-parse", "--short", commit).stdout.strip()
    runs = os.path.join(os.path.dirname(pdir), "runs")
    dest = os.path.join(runs, os.path.basename(pdir), f"plugin-{short}")
    if not os.path.isdir(dest):
        extract(top, f"{commit}:{os.path.dirname(os.path.dirname(found[0]))}", runs, dest)
    os.execve(sys.executable, [sys.executable, os.path.join(dest, "scripts", "run-phase.py"), *sys.argv[1:]],
              {**os.environ, "PHASED_DELIVERY_SNAPSHOT": dest})


def run(a):
    pdir = os.path.realpath(a.phase_dir)
    plan_dir = os.path.dirname(pdir)
    runs = os.path.join(plan_dir, "runs")
    work = a.work or os.path.join(runs, os.path.basename(pdir), time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
    os.makedirs(work, exist_ok=True)
    if not a.work:
        ignore_runs(runs)
    open_feed(work)
    rec = plan_check.read_json(os.path.join(pdir, "phase.json"))["record"]
    # a rerun means the session has handled the halt; resuming reads the records only
    if rec.get("halt") and not rec.get("built"):
        set_halt(pdir, plan_dir, None)
    top = build_check.toplevel(a.repo)
    c = SimpleNamespace(
        a=a, pdir=pdir, plan_dir=plan_dir, top=top, work=work,
        available=os.path.join(plan_dir, "models-available.json"),
        profiles=["--profiles", a.profiles] if a.profiles else [],
        subject_suffix=a.build["subject_suffix"], suite=a.build["suite"],
        trailers=[x for line in a.build["trailers"] for x in ("--extra-trailer", line)],
        instructions="- Project instructions: "
                     + (", ".join(f"`{os.path.join(top, p)}`" for p in a.build["instructions"]) or "none"))
    if rec.get("built"):  # already built: report it and write nothing
        print("\n".join(report(c, None)))
        return 0
    say(f"phase {os.path.basename(pdir)}: start")
    try:
        pre_phase(c, read_stages(pdir))
        stage_loop(c)
        review_and_fix(c)
        step("finish", None, finish, c)
        say("finish: built")
        halt = None
    except Halt as h:
        halt = {"step": h.step, "stage": h.stage, "reason": h.reason, "detail": h.detail, "next": NEXT[h.reason]}
        set_halt(pdir, plan_dir, halt)
        say(f"halted at {h.step}" + (f" {h.stage}" if h.stage else "") + f": {h.reason}")
    print("\n".join(report(c, halt)))
    return 10 if halt else 0


def parse_args(argv):
    p = argparse.ArgumentParser(prog="run-phase.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("phase_dir")
    p.add_argument("--repo", default=".")
    p.add_argument("--profiles")
    p.add_argument("--work")
    a = p.parse_args(argv)
    if not os.path.isfile(os.path.join(a.phase_dir, "phase.json")):
        p.error(f"not a phase folder (no phase.json): {a.phase_dir}")
    path = os.path.join(os.path.dirname(os.path.realpath(a.phase_dir)), "build.json")
    try:
        with open(path) as f:
            build = json.load(f)
    except (OSError, ValueError) as e:
        p.error(f"{path}: {e}")
    if not isinstance(build, dict):
        p.error(f"{path}: not a JSON object")
    for key, kind in BUILD_KEYS.items():
        if key not in build:
            p.error(f"{path}: missing key {key}")
        value = build[key]
        if not isinstance(value, kind) or (kind is list and not all(isinstance(x, str) for x in value)):
            p.error(f"{path}: {key} must be " + ("a list of strings" if kind is list else "a string"))
    try:
        practice_settings.load_settings(build_check.toplevel(a.repo), os.path.dirname(path))
    except ValueError as e:
        p.error(str(e))
    return argparse.Namespace(**vars(a), build=build)


if __name__ == "__main__":
    args = parse_args(sys.argv[1:])
    if not SNAPSHOT:
        reexec_repo_plugin(args)
    sys.exit(run(args))
