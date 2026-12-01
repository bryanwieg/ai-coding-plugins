#!/usr/bin/env python3
"""assess-run.py PLAN_DIR [--repo R] [--transcripts DIR]: print a plan's fact sheet as Markdown; writes nothing.

Gathers every fact about one plan's build from plan.json, each phase's phase.json, stage files and
review.json, and stage-stats.sh over the plan's commits. Works on a partly built plan: what is not
recorded says None., not built or unknown. Exits 2 when plan.json is missing or unreadable."""
import argparse
import calendar
from collections import Counter
import importlib.util
import os
import subprocess
import sys
import time
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("plan_check", os.path.join(HERE, "plan-check.py"))
plan_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plan_check)
_spec = importlib.util.spec_from_file_location("build_check", os.path.join(HERE, "build-check.py"))
build_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_check)

SECTIONS = ("Plan", "Time", "Tokens by role", "Failures", "Halts", "Revisions", "Review findings",
            "Process feedback", "Planning sessions", "Work by model")


def read_phase(plan_dir, entry):
    """One phase of plan.json with its records; a missing phase folder or file reads as empty."""
    pdir = os.path.join(plan_dir, entry["dir"])
    pj_path, review_path = os.path.join(pdir, "phase.json"), os.path.join(pdir, "review.json")
    pj = plan_check.read_json(pj_path) if os.path.isfile(pj_path) else {"brief": {}, "record": {}}
    stages = ({n[:-5]: plan_check.read_json(os.path.join(pdir, n)) for n in plan_check.stage_files(pdir)}
              if os.path.isdir(pdir) else {})
    return SimpleNamespace(id=entry["phase"], name=entry["name"], rec=pj["record"],
                           notes=pj["brief"].get("notes", []), stages=stages,
                           review=plan_check.read_json(review_path) if os.path.isfile(review_path) else None)


def attempts(ph):
    """(stage id, attempt) of every attempt of the phase, in stage order."""
    return [(sid, a) for sid, s in ph.stages.items() for a in build_check.attempts_of(s)]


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
        tries = [a for _, a in attempts(ph)]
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
    return [*(("fix" if a["fix"] else "build", sid, a) for ph in phases for sid, a in attempts(ph)),
            *((r["stage"], ph.id, r) for ph in phases for r in ph.rec.get("runs", []))]


def token_table(head, rows):
    """A Markdown table of calls, tokens, cost and unknown counts per key of ROWS ({key tuple: [entries]})."""
    lines = [f"| {' | '.join(head)} | Calls | Tokens | Cost | Unknown tokens | Unknown cost |",
             "|" + "---|" * (len(head) + 5)]
    for key, entries in rows.items():
        tokens = sum(x["tokens"] for x in entries if x["tokens"] is not None)
        cost = sum(x["cost"] for x in entries if x["cost"] is not None)
        lines.append(f"| {' | '.join(key)} | {len(entries)} | {tokens:g} | ${cost:.2f} | "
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
    tried = [(sid, a) for ph in phases for sid, a in attempts(ph)]
    suites = [(ph.id, s) for ph in phases for s in ph.rec.get("suite", []) if s["exit"] != 0]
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


def findings_section(phases):
    lines = []
    for ph in phases:
        if ph.review is None:
            continue
        status = {f["index"]: f["status"] for f in ph.rec.get("findings", [])}
        counts = Counter((f["type"], f["action"], status.get(i, "unknown")) for i, f in enumerate(ph.review["findings"]))
        lines += [f"- {ph.id} {t}, {a}, {s}: {n}" for (t, a, s), n in sorted(counts.items())]
    return lines


def feedback_section(phases):
    return [f"- {where} {role} ({who(x)}): {x['feedback']}" for role, where, x in calls(phases) if "feedback" in x]


def work_section(phases, repo):
    """stage-stats.sh from the first phase's start to the plan's latest commit, so later plans stay out."""
    started = [ph.rec["start_commit"] for ph in phases if ph.rec.get("start_commit")]
    if not started:
        return None
    ours = [c for ph in phases for c in [ph.rec.get("built"), *(s["record"].get("commit") for s in ph.stages.values()),
                                         *(a["commit"] for _, a in attempts(ph))] if c]
    git = ["git", "-C", repo, "rev-list", "-n", "1", "--topo-order", *ours]
    last = subprocess.run(git, capture_output=True, text=True, check=True).stdout.strip() if ours else started[0]
    return subprocess.run(["sh", os.path.join(HERE, "stage-stats.sh"), f"{started[0]}..{last}"], cwd=repo,
                          capture_output=True, text=True, check=True).stdout.rstrip()


def section(title, lines):
    return f"## {title}\n\n" + ("\n".join(lines) if lines else "None.")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("plan_dir")
    p.add_argument("--repo", default=".")
    p.add_argument("--transcripts", default=os.path.expanduser("~/.claude/projects"))
    args = p.parse_args()
    plan_path = os.path.join(args.plan_dir, "plan.json")
    try:
        plan = plan_check.read_json(plan_path)
    except (OSError, ValueError) as e:
        sys.exit(print(f"assess-run.py: cannot read {plan_path}: {e}", file=sys.stderr) or 2)
    phases = [read_phase(args.plan_dir, entry) for entry in plan["phases"]]
    bodies = [plan_section(plan, phases), time_section(phases), tokens_section(phases), failures_section(phases),
              halts_section(phases), revisions_section(phases), findings_section(phases), feedback_section(phases),
              ["unknown: transcripts are not read yet"]]
    work = work_section(phases, args.repo)
    print(f"# Assessment facts: {plan['description']}\n")
    print("\n\n".join([*(section(t, b) for t, b in zip(SECTIONS, bodies)), work or section(SECTIONS[-1], [])]))


if __name__ == "__main__":
    main()
