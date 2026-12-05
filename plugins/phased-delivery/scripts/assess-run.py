#!/usr/bin/env python3
"""assess-run.py PLAN_DIR [--repo R] [--transcripts DIR] [--table T] [--observed [PATH] [--plans DIR]]: print a
plan's fact sheet as Markdown.

Gathers every fact about one plan's build from plan.json, each phase's phase.json, stage files and
review files, and stage-stats.sh over the plan's commits. Works on a partly built plan: what is not
recorded says None., not built or unknown. Exits 2 when plan.json is missing or unreadable. Writes nothing unless
--observed: then also the observed levels (default the selector's path) and the Fable week's rates, from every plan
under --plans (default PLAN_DIR's parent); T maps a recorded pick name to its candidate."""
import argparse
import calendar
from collections import Counter
import glob
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from types import SimpleNamespace

import assess_load
import router

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("plan_check", os.path.join(HERE, "plan-check.py"))
plan_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plan_check)
_spec = importlib.util.spec_from_file_location("build_check", os.path.join(HERE, "build-check.py"))
build_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_check)
_spec = importlib.util.spec_from_file_location("select_models", os.path.join(HERE, "select-models.py"))
select_models = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(select_models)

TOKEN_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
WINDOWS = ("Planning", "Build session")
SECTIONS = ("Plan", "Time", "Tokens by role", "Failures", "Halts", "Revisions", "Review findings",
            "Process feedback", "Planning sessions", "Load and routing", "Work by model")


def read_phase(plan_dir, entry):
    """One phase of plan.json with its records; a missing phase folder or file reads as empty."""
    pdir = os.path.join(plan_dir, entry["dir"])
    pj_path = os.path.join(pdir, "phase.json")
    pj = plan_check.read_json(pj_path) if os.path.isfile(pj_path) else {"brief": {}, "record": {}}
    stages = ({n[:-5]: plan_check.read_json(os.path.join(pdir, n)) for n in plan_check.stage_files(pdir)}
              if os.path.isdir(pdir) else {})
    reviews = {key: plan_check.read_json(os.path.join(pdir, n)) for key, n in build_check.REVIEW_FILES.items()
               if os.path.isfile(os.path.join(pdir, n))}
    return SimpleNamespace(id=entry["phase"], name=entry["name"], dir=entry["dir"], rec=pj["record"],
                           notes=pj["brief"].get("notes", []), stages=stages, reviews=reviews)


def plan_phases(plan_dir):
    return [read_phase(plan_dir, entry) for entry in plan_check.read_json(os.path.join(plan_dir, "plan.json"))["phases"]]


def write_observed(args):
    """--observed: observed levels and the Fable rates from every plan under --plans."""
    top = args.plans or os.path.dirname(os.path.abspath(args.plan_dir))
    plan_dirs = sorted(os.path.dirname(p) for p in glob.glob(os.path.join(top, "*", "plan.json")))
    rows = [row for d in plan_dirs for row in assess_load.stage_rows(d, plan_phases(d))]
    assess_load.write_observed(args.observed, rows, router.load_table(args.table))
    assess_load.relearn(plan_dirs)


def seconds_of(stamp):
    return calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ"))


def span(total):
    return f"{total // 60}m {total % 60}s"


def who(x):
    return f"{x['model']} {x['effort']}"


def plan_section(plan, phases):
    stages = [s for ph in phases for s in ph.stages.values()]
    lines = [f"- Description: {plan['description']}", f"- Size: {plan['size']['verdict']}",
             f"- Phases built: {sum(bool(ph.rec.get('built')) for ph in phases)} of {len(phases)}",
             f"- Stages committed: {sum(bool(s['record'].get('commit')) for s in stages)} of {len(stages)}"]
    return lines + [f"- {ph.id} {ph.name}: " + (f"built at {ph.rec['built']}" if ph.rec.get("built") else "not built")
                    for ph in phases]


def known_sum(entries, key):
    """'3m 2s' of KEY over ENTRIES, with how many lack it; 'unknown' when none has it."""
    have = [x[key] for x in entries if key in x]
    missing = len(entries) - len(have)
    if not entries:
        return "none"
    return "unknown" if not have else span(sum(have)) + (f" ({missing} unknown)" if missing else "")


def time_section(phases):
    lines = []
    for ph in phases:
        tries = [a for _, a in assess_load.attempts(ph)]
        timed = tries + ph.rec.get("runs", [])
        entries = timed + ph.rec.get("suite", [])
        starts = [seconds_of(x["started"]) for x in entries if "started" in x]
        ends = [seconds_of(x["started"]) + x["seconds"] for x in entries if "started" in x and "seconds" in x] + \
               [seconds_of(x["check_started"]) + x["check_seconds"] for x in tries
                if "check_started" in x and "check_seconds" in x]
        if not starts:
            continue
        halts = ph.rec.get("halts", [])
        cleared = [h for h in halts if h["cleared"]]
        wait = span(sum(seconds_of(h["cleared"]) - seconds_of(h["raised"]) for h in cleared)) if cleared else "none"
        still = len(halts) - len(cleared)
        elapsed = span(max(ends) - min(starts)) if ends else "unknown"
        # an attempt timed by its call without check_seconds ran no checks (as run-phase.py's time_line)
        checked = [x for x in tries if "check_seconds" in x or "seconds" not in x]
        lines.append(f"- {ph.id} {ph.name}: elapsed {elapsed}, model {known_sum(timed, 'model_seconds')}, "
                     f"checks {known_sum(checked, 'check_seconds')}, suite {known_sum(ph.rec.get('suite', []), 'seconds')}, "
                     f"halt wait {wait}" + (f" ({still} open)" if still else ""))
    return lines


def calls(phases):
    """(role, where, entry) of every call: build and fix attempts, review, prepare and revise runs."""
    tried = sum(map(assess_load.attempts, phases), [])
    return [*(("fix" if a["fix"] else "build", sid, a) for sid, a in tried),
            *((r["stage"], pid, r) for pid, r in recorded(phases, "runs"))]


def recorded(phases, key):
    """(phase id, entry) of each entry of the phases' record lists KEY."""
    found = []
    for ph in phases:
        found.extend((ph.id, x) for x in ph.rec.get(key, []))
    return found


def token_table(head, rows):
    """A Markdown table of calls, tokens, cost and unknown counts per key of ROWS ({key tuple: [entries]})."""
    lines = [f"| {' | '.join(head)} | Calls | Tokens | Cost | Unknown tokens | Unknown cost |",
             "|" + "---|" * (len(head) + 5)]
    for key, entries in rows.items():
        tokens = sum(x["tokens"] for x in entries if x["tokens"] is not None)
        cost = sum(x["cost"] for x in entries if x["cost"] is not None)
        lines.append(f"| {' | '.join(key)} | {len(entries)} | {tokens:.0f} | ${cost:.2f} | "
                     f"{sum(x['tokens'] is None for x in entries)} | {sum(x['cost'] is None for x in entries)} |")
    return lines


def tokens_section(phases):
    every = calls(phases)
    if not every:
        return []
    by_role, by_model = {}, {}
    for role, _, x in every:
        by_role.setdefault((role,), []).append(x)
        by_model.setdefault((x["model"], x["effort"]), []).append(x)
    return token_table(("Role",), by_role) + [""] + token_table(("Model", "Effort"), by_model)


def failures_section(phases):
    tried = sum(map(assess_load.attempts, phases), [])
    suites = [(pid, s) for pid, s in recorded(phases, "suite") if s["exit"] != 0]
    if not tried and not suites:
        return []
    counts = Counter(a["result"] for _, a in tried)
    lines = ["Attempts by result: " + (", ".join(f"{r} {n}" for r, n in sorted(counts.items())) or "none")]
    lines += [f"- {sid} revision {a['revision']} attempt {a['n']}{' fix' if a['fix'] else ''} ({who(a)}): "
              f"{a['result']}: {a['why'] or 'unknown'}" for sid, a in tried if a["result"] != "accepted"]
    return lines + [f"- suite of phase {pid} at {s['when']} ({s['started']}): exit {s['exit']}" for pid, s in suites]


def halts_section(phases):
    lines = []
    for ph in phases:
        halts = ph.rec.get("halts")
        if halts is None and ph.rec.get("halt"):  # recorded before the halt history: no times
            halts = [{**ph.rec["halt"], "raised": None, "cleared": None}]
        for h in halts or []:
            wait = ("unknown" if h["raised"] is None else
                    span(seconds_of(h["cleared"]) - seconds_of(h["raised"])) if h["cleared"] else "open")
            lines.append(f"- {ph.id} {h['step']} {h['stage'] or '-'}: {h['reason']}, wait {wait}" + (f": {h['detail']}" if h["detail"] else ""))
    return lines


def revisions_section(phases):
    lines = []
    for ph in phases:
        for sid, s in ph.stages.items():
            rev = s["brief"]["revision"]
            if rev > 1:
                accepted = any(a["revision"] == rev and a["result"] == "accepted" for a in build_check.attempts_of(s))
                lines.append(f"- {sid} built at revision {rev}: latest revision "
                             + ("accepted" if accepted else "not accepted"))
        lines += [f"- {ph.id} {r['stage']} ({who(r)}): {r['why'].removeprefix('Result: ') or 'unknown'}"
                  for r in ph.rec.get("runs", []) if r["stage"] in ("prepare", "revise")]
    notes = sum("at build:" in n for ph in phases for n in ph.notes)
    return lines + ([f"Build-time review notes: {notes}"] if notes else [])


def pass_counts(ph, key, review):
    """'- 03 structure round 1 type, action, status: N' lines of one review file; record entries without pass
    are conformance round 1."""
    status = {f["index"]: f["status"] for f in ph.rec.get("findings", [])
              if (f.get("pass", "conformance"), f.get("round", 1)) == key}
    counts = Counter((f["type"], f["action"], status.get(i, "unknown")) for i, f in enumerate(review["findings"]))
    return [f"- {ph.id} {key[0]} round {key[1]} {t}, {a}, {s}: {n}" for (t, a, s), n in sorted(counts.items())]


def allow_lines(ph, sid, stage):
    return [f"- {ph.id} {sid} allow {x['where']} {x['metric']} {x['value']}: {x['why']}"
            for x in stage["brief"].get("allow", [])]


def findings_section(phases):
    lines = []
    for ph in phases:
        lines += sum((pass_counts(ph, key, review) for key, review in ph.reviews.items()), [])
        lines += sum((allow_lines(ph, sid, s) for sid, s in ph.stages.items()), [])
    return lines


def feedback_section(phases):
    return [f"- {where} {role} ({who(x)}): {x['feedback']}" for role, where, x in calls(phases) if "feedback" in x]


def work_section(phases, repo):
    """stage-stats.sh from the first phase's start to the plan's latest commit, so later plans stay out."""
    started = [ph.rec["start_commit"] for ph in phases if ph.rec.get("start_commit")]
    if not started:
        return None
    commits = [a["commit"] for _, a in sum(map(assess_load.attempts, phases), [])]
    for ph in phases:
        commits.extend([ph.rec.get("built"), *(s["record"].get("commit") for s in ph.stages.values())])
    ours = [c for c in commits if c]
    git = ["git", "-C", repo, "rev-list", "-n", "1", "--topo-order", *ours]
    last = subprocess.run(git, capture_output=True, text=True, check=True).stdout.strip() if ours else started[0]
    return subprocess.run(["sh", os.path.join(HERE, "stage-stats.sh"), f"{started[0]}..{last}"], cwd=repo,
                          capture_output=True, text=True, check=True).stdout.rstrip()


def read_text(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def read_transcript(path):
    """(raw line, entry or None when the line is not a JSON object) of each non-empty line."""
    return [(line, assess_load.parsed(line)) for line in read_text(path).splitlines() if line.strip()]


def session_of(path):
    """The main transcript of PATH: itself, or <session>.jsonl for <session>/subagents/*.jsonl."""
    parent = os.path.dirname(path)
    return os.path.dirname(parent) + ".jsonl" if os.path.basename(parent) == "subagents" else path


def first_stamp(lines):
    return next((e["timestamp"] for _, e in lines if e and e.get("timestamp")), None)


def requests(lines):
    """Assistant entries with usage and timestamp, one per API request: its other entries repeat the usage."""
    seen, kept = set(), []
    for _, e in lines:
        message = (e or {}).get("message")
        if not (e and e.get("type") == "assistant" and e.get("timestamp") and isinstance(message, dict)
                and isinstance(message.get("usage"), dict)):
            continue
        key = e.get("requestId") or message.get("id")
        if key is None or key not in seen:
            seen.add(key)
            kept.append(e)
    return kept


def tokens_of(e):
    return sum(e["message"]["usage"].get(k) or 0 for k in TOKEN_KEYS)


def final_verdict(lines):
    texts = [b.get("text", "") for _, e in lines if e and e.get("type") == "assistant" and isinstance(e.get("message"), dict)
             for b in e["message"].get("content") or [] if isinstance(b, dict) and b.get("type") == "text"]
    found = re.findall(r"^Verdict:.*$", texts[-1], re.M) if texts else []
    return found[-1] if found else "unknown"


def plan_review(path, lines, names):
    """'path: description, model effort, tokens N, Verdict: ...' when PATH reviews this plan, else None."""
    asked = next((raw for raw, e in lines if e and e.get("type") == "user"), "")
    if not (("Plan reviewer directions" in asked or "plan-reviewer.md" in asked)
            and any(names.search(raw) for raw, _ in lines)):
        return None
    meta_path = path[:-len(".jsonl")] + ".meta.json"
    meta = json.loads(read_text(meta_path)) if os.path.isfile(meta_path) else {}
    kept = requests(lines)
    model = meta.get("model") or (kept[0]["message"].get("model") if kept else None) or "unknown"
    effort = meta.get("effort") or (kept[0].get("effort") if kept else None) or "default"
    return (f"{path}: {meta.get('description', 'unknown')}, {model} {effort}, "
            f"tokens {sum(map(tokens_of, kept))}, {final_verdict(lines)}")


def planning_section(phases, plan_dir, repo, folder):
    """Tokens and times of the Claude Code sessions naming the plan: planning before its first recorded start,
    the build session up to its last recorded end, each from the session's first mention of the plan."""
    absolute = os.path.abspath(plan_dir)
    paths = sorted({absolute, os.path.relpath(absolute, os.path.abspath(repo))}, key=len, reverse=True)
    names = re.compile("(?:" + "|".join(map(re.escape, paths)) + ")(?![A-Za-z0-9_-])")
    files = glob.glob(os.path.join(folder, "**", "*.jsonl"), recursive=True)
    sessions = sorted({session_of(p) for p in files if names.search(read_text(p))})
    if not sessions:
        return [f"unknown: no transcript under {folder} names {absolute}"]
    timed = [x for _, _, x in calls(phases) if "started" in x]
    start = min((seconds_of(x["started"]) for x in timed), default=None)
    end = max((seconds_of(x["started"]) + x["seconds"] for x in timed if "seconds" in x), default=start)

    def window(stamp):
        t = seconds_of(stamp[:19] + "Z")
        return "Planning" if start is None or t < start else "Build session" if t <= end else None

    units, skipped = [], 0  # (window, session, subagent path or None, requests, lines)
    for session in sessions:
        subs = sorted(glob.glob(os.path.join(session[:-len(".jsonl")], "subagents", "*.jsonl")))
        read = {p: read_transcript(p) for p in [session, *subs] if os.path.isfile(p)}
        skipped += sum(e is None for lines in read.values() for _, e in lines)
        mentions = [e["timestamp"] for lines in read.values() for raw, e in lines
                    if e and e.get("timestamp") and names.search(raw)]
        if not mentions:
            continue
        first = min(mentions)
        for path, lines in read.items():
            if path == session:
                kept = [e for e in requests(lines) if e["timestamp"] >= first]
                units += [(w, session, None, [e for e in kept if window(e["timestamp"]) == w], lines) for w in WINDOWS]
            elif (stamp := first_stamp(lines)) and stamp >= first and window(stamp):
                units.append((window(stamp), session, path, requests(lines), lines))
    lines = []
    for w in WINDOWS:
        group = [u for u in units if u[0] == w and (u[2] or u[3])]
        lines += ["", f"### {w}", ""]
        if not group:
            lines.append("None.")
            continue
        stamps = sorted([e["timestamp"] for u in group for e in u[3]] + [first_stamp(u[4]) for u in group if u[2]])
        rows = Counter()
        for _, _, sub, kept, _ in group:
            source = "session" if sub is None else "subagent " + os.path.basename(sub)[:-len(".jsonl")]
            for e in kept:
                rows[(source, e["message"].get("model") or "unknown", e.get("effort") or "default")] += tokens_of(e)
        lines += [f"- Sessions: {len({u[1] for u in group})}, subagent files: {sum(bool(u[2]) for u in group)}",
                  f"- From {stamps[0]} to {stamps[-1]}", "", "| Source | Model | Effort | Tokens |", "|---|---|---|---|"]
        lines += [f"| {s} | {m} | {f} | {n} |" for (s, m, f), n in rows.items()]
    reviews = sorted(((first_stamp(u[4]), plan_review(u[2], u[4], names)) for u in units if u[2]), key=lambda r: r[0])
    found = [r for _, r in reviews if r]
    lines += ["", f"Plan reviews: {len(found)} rounds"] + [f"{i}. {r}" for i, r in enumerate(found, 1)]
    return lines[1:] + ([f"skipped lines: {skipped}"] if skipped else [])


def section(title, lines):
    return f"## {title}\n\n" + ("\n".join(lines) if lines else "None.")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("plan_dir")
    p.add_argument("--repo", default=".")
    p.add_argument("--transcripts", default=os.path.expanduser("~/.claude/projects"))
    p.add_argument("--table", default=select_models.DEFAULT_TABLE)
    p.add_argument("--observed", nargs="?", const=select_models.default_observed())
    p.add_argument("--plans")
    args = p.parse_args()
    plan_path = os.path.join(args.plan_dir, "plan.json")
    try:
        plan = plan_check.read_json(plan_path)
    except (OSError, ValueError) as e:
        sys.exit(print(f"assess-run.py: cannot read {plan_path}: {e}", file=sys.stderr) or 2)
    phases = plan_phases(args.plan_dir)
    bodies = [plan_section(plan, phases), time_section(phases), tokens_section(phases), failures_section(phases),
              halts_section(phases), revisions_section(phases), findings_section(phases), feedback_section(phases),
              planning_section(phases, args.plan_dir, args.repo, args.transcripts),
              assess_load.load_section(args.plan_dir, phases, args.repo)]
    work = work_section(phases, args.repo)
    print(f"# Assessment facts: {plan['description']}\n")
    print("\n\n".join([*(section(t, b) for t, b in zip(SECTIONS, bodies)), work or section(SECTIONS[-1], [])]))
    if args.observed:
        write_observed(args)


if __name__ == "__main__":  # the command runs pd; old scripts and the parity tests still load the module body
    import pd_command
    sys.exit(pd_command.run("assess_run", sys.argv[1:]))
