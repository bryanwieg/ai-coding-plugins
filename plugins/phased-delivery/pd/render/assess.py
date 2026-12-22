"""The assessment fact sheet's Markdown: its title and its ## sections in order, an empty section as None."""

from collections import Counter
import itertools

from pd.data.plan import RecordedPhase
from pd.render.planning import driver_briefs_line, item_verdicts_line, planned_line, revise_lines, run_line
from pd.render.report import calls_line
from pd.render.stats import TITLE
from pd.rules.split import run_tool
from pd.rules.stamps import seconds_of

# format contract: the assess skill names the fact sheet's sections
SECTIONS = ("Plan", "Time", "Tokens by role", "Failures", "Halts", "Revisions", "Review findings", "Tests",
            "Process feedback", "Planning sessions", "Planning calls", "Load and routing", TITLE)


def record_sections(plan: dict, phases: list[RecordedPhase], planned: list[dict] | tuple = ()) -> list[list[str]]:
    """The bodies of Plan, Time, Tokens by role, Failures, Halts, Revisions, Review findings, Tests and
    Process feedback; planned holds the planning runs, counted in Plan's calls."""
    return [_plan_lines(plan, phases, planned), _time_lines(phases), _token_lines(phases), _failure_lines(phases),
            _halt_lines(phases), _revision_lines(phases), _finding_lines(phases), _test_lines(phases),
            _feedback_lines(phases)]


def sheet(description: str, bodies: list[list[str]], work: str | None) -> str:
    """The fact sheet of the plan described by description: each body under its section, then the work report."""
    parts = [_section(title, body) for title, body in zip(SECTIONS, bodies)]
    return f"# Assessment facts: {description}\n\n" + "\n\n".join([*parts, work or _section(TITLE, [])]) + "\n"


def planning_calls(planning: dict | None, phases: list[RecordedPhase], picks: dict) -> list[str]:
    """The Planning calls body, none without planning.json: each call and the sums per layer, the recorded item
    verdicts, the driver-written briefs, boundary rejections, the pick mix as planned and as built, and first-try
    failures by the pick of the brief call that wrote each stage's brief, or the driver; picks maps a call's
    (tool, model, effort) to its pick name."""
    if planning is None:
        return []
    runs = planning["runs"]
    stages = list(itertools.chain.from_iterable(ph.stages.values() for ph in phases))
    built = [(sid, picks.get((run_tool(a), a["model"], a["effort"]), "unknown"), a)
             for sid, a in _first_builds(phases).items()]
    entries = itertools.chain.from_iterable(ph.stages.items() for ph in phases)
    driven = {sid for sid, s in entries if s.get("record", {}).get("brief_by") == "driver"}
    layers = dict.fromkeys(x["layer"] for x in runs)
    return [*(f"- {run_line(x)}" for x in runs), *(f"- {line}" for line in revise_lines(runs)),
            *(_layer_line(layer, runs) for layer in layers),
            f"- Boundary rejections: {sum(x['result'] == 'rejected' for x in runs)}",
            f"- {item_verdicts_line(stages)}", f"- {driver_briefs_line(stages)}",
            f"- {planned_line(planning)}", _built_line(built), _writer_line(built, runs, driven, picks)]


def _first_builds(phases):
    """{stage id: its first build attempt} of the stages built at least once."""
    found = {}
    for sid, a in _tries(phases):
        if not a["fix"]:
            found.setdefault(sid, a)
    return found


def _layer_line(layer, runs):
    mine = [x for x in runs if x["layer"] == layer]
    steps = Counter(x.get("step", "draft") for x in mine)
    by_step = ", ".join(f"{name} {steps[name]}" for name in ("draft", "items", "retry", "check") if steps[name])
    return (f"- Layer {layer}: {len(mine)} calls ({by_step}), tokens {_total(mine, 'tokens', '{}')}, cache read "
            f"{_total(mine, 'cache_read', '{}')}, cost {_total(mine, 'cost', '${:.2f}')}, "
            f"seconds {_total(mine, 'seconds', '{}')}")


def _total(entries, key, fmt):
    # a stalled or uncosted call records "unknown", not a number
    known = [x[key] for x in entries if isinstance(x[key], (int, float))]
    missing = len(entries) - len(known)
    return fmt.format(sum(known)) + (f" ({missing} unknown)" if missing else "")


def _built_line(built):
    counts = Counter((run_tool(a), pick) for _, pick, a in built)
    tools = []
    for tool, found in itertools.groupby(sorted(counts.items()), key=lambda x: x[0][0]):
        tools.append(f"{tool}: " + ", ".join(f"{pick}: {n}" for (_, pick), n in found))
    return "- Picks as built: " + ("; ".join(tools) or "none")


def _writer_line(built, runs, driven, picks):
    """First-try failures over first builds, grouped by the pick of the stage's last accepted brief call, or `driver`
    for a stage of driven, whose brief the driver wrote."""
    briefs = [x for x in runs if x["layer"] == "brief" and x["result"] == "accepted"]
    called = {x["stage"]: picks.get((run_tool(x), x["model"], x["effort"]), "unknown") for x in briefs}
    writers = {**called, **dict.fromkeys(driven, "driver")}
    groups = {}
    for sid, _, a in built:
        groups.setdefault(writers.get(sid, "unknown"), []).append(a["result"] != "accepted")
    found = ", ".join(f"{t}: {sum(g)} of {len(g)}" for t, g in sorted(groups.items()))
    return "- First-try failures by brief writer's pick: " + (found or "none")


def _role(attempt):
    if not attempt["fix"]:
        return "build"
    return "fix fork" if (attempt.get("session") or {}).get("mode") == "fork" else "fix"


def calls(phases: list[RecordedPhase]) -> list[tuple[str, str, dict]]:
    """(role, where, entry) of every call: build and fix attempts, review, prepare and revise runs."""
    tried = [(_role(a), sid, a) for sid, a in _tries(phases)]
    return tried + [(r["stage"], pid, r) for pid, r in _recorded(phases, "runs")]


def _section(title, lines):
    return f"## {title}\n\n" + ("\n".join(lines) if lines else "None.")


def _tries(phases):
    """(stage id, attempt) of every attempt of the phases, in phase and stage order."""
    found = []
    for ph in phases:
        for sid, s in ph.stages.items():
            found.extend((sid, a) for a in s["record"].get("attempts", []))
    return found


def _recorded(phases, key):
    """(phase id, entry) of each entry of the phases' record lists key."""
    found = []
    for ph in phases:
        found.extend((ph.id, x) for x in ph.rec.get(key, []))
    return found


def _span(total):
    return f"{total // 60}m {total % 60}s"


def _who(x):
    return f"{x['model']} {x['effort']}"


def _plan_lines(plan, phases, planned):
    stages = list(itertools.chain.from_iterable(ph.stages.values() for ph in phases))
    lines = [f"- Description: {plan['description']}", f"- Size: {plan['size']['verdict']}",
             f"- Phases built: {sum(bool(ph.rec.get('built')) for ph in phases)} of {len(phases)}",
             f"- Stages committed: {sum(bool(s['record'].get('commit')) for s in stages)} of {len(stages)}",
             f"- {calls_line([*planned, *(x for _, _, x in calls(phases))])}"]
    return lines + [f"- {ph.id} {ph.name}: " + (f"built at {ph.rec['built']}" if ph.rec.get("built") else "not built")
                    for ph in phases]


def _known_sum(entries, key):
    """'3m 2s' of key over entries, with how many lack it; 'unknown' when none has it."""
    have = [x[key] for x in entries if key in x]
    missing = len(entries) - len(have)
    if not entries:
        return "none"
    if not have:
        return "unknown"
    return _span(sum(have)) + (f" ({missing} unknown)" if missing else "")


def _time_lines(phases):
    return [line for line in map(_phase_time, phases) if line]


def _phase_time(ph):
    """One phase's Time line, None when nothing of it was timed."""
    tries = [a for _, a in _tries([ph])]
    timed = tries + ph.rec.get("runs", [])
    suite = ph.rec.get("suite", [])
    started = [x for x in timed + suite if "started" in x]
    if not started:
        return None
    starts = [seconds_of(x["started"]) + x["seconds"] for x in started if "seconds" in x]
    checks = [seconds_of(x["check_started"]) + x["check_seconds"] for x in tries
              if "check_started" in x and "check_seconds" in x]
    ends = starts + checks
    elapsed = _span(max(ends) - min(seconds_of(x["started"]) for x in started)) if ends else "unknown"
    # an attempt timed by its call without check_seconds ran no checks (as the driver's time_line)
    checked = [x for x in tries if "check_seconds" in x or "seconds" not in x]
    return (f"- {ph.id} {ph.name}: elapsed {elapsed}, model {_known_sum(timed, 'model_seconds')}, "
            f"checks {_known_sum(checked, 'check_seconds')}, suite {_known_sum(suite, 'seconds')}, "
            f"halt wait {_halt_wait(ph.rec.get('halts', []))}")


def _halt_wait(halts):
    cleared = [h for h in halts if h["cleared"]]
    wait = _span(sum(seconds_of(h["cleared"]) - seconds_of(h["raised"]) for h in cleared)) if cleared else "none"
    still = len(halts) - len(cleared)
    return wait + (f" ({still} open)" if still else "")


def _token_table(head, rows):
    """A Markdown table of calls, tokens, cost and unknown counts per key of rows ({key tuple: [entries]})."""
    lines = [f"| {' | '.join(head)} | Calls | Tokens | Cost | Unknown tokens | Unknown cost |",
             "|" + "---|" * (len(head) + 5)]
    for key, entries in rows.items():
        tokens = sum(x["tokens"] for x in entries if x["tokens"] is not None)
        cost = sum(x["cost"] for x in entries if x["cost"] is not None)
        lines.append(f"| {' | '.join(key)} | {len(entries)} | {tokens:.0f} | ${cost:.2f} | "
                     f"{sum(x['tokens'] is None for x in entries)} | {sum(x['cost'] is None for x in entries)} |")
    return lines


def _token_lines(phases):
    every = calls(phases)
    if not every:
        return []
    by_role, by_model = {}, {}
    for role, _, x in every:
        by_role.setdefault((role,), []).append(x)
        by_model.setdefault((x["model"], x["effort"]), []).append(x)
    return _token_table(("Role",), by_role) + [""] + _token_table(("Model", "Effort"), by_model)


def _failure_lines(phases):
    tried = _tries(phases)
    suites = [(pid, s) for pid, s in _recorded(phases, "suite") if s["exit"] != 0]
    if not tried and not suites:
        return []
    counts = Counter(a["result"] for _, a in tried)
    lines = ["Attempts by result: " + (", ".join(f"{r} {n}" for r, n in sorted(counts.items())) or "none")]
    lines += [f"- {sid} revision {a['revision']} attempt {a['n']}{' fix' if a['fix'] else ''} ({_who(a)}): "
              f"{a['result']}: {a['why'] or 'unknown'}" for sid, a in tried if a["result"] != "accepted"]
    return lines + [f"- suite of phase {pid} at {s['when']} ({s['started']}): exit {s['exit']}" for pid, s in suites]


def _halts(phases):
    """(phase, halt) of every halt; one recorded before the halt history has no times."""
    found = []
    for ph in phases:
        history = ph.rec.get("halts")
        untimed = [{**ph.rec["halt"], "raised": None, "cleared": None}] if ph.rec.get("halt") else []
        found.extend((ph, h) for h in (untimed if history is None else history))
    return found


def _wait(h):
    if h["raised"] is None:
        return "unknown"
    return _span(seconds_of(h["cleared"]) - seconds_of(h["raised"])) if h["cleared"] else "open"


def _halt_lines(phases):
    return [f"- {ph.id} {h['step']} {h['stage'] or '-'}: {h['reason']}, wait {_wait(h)}"
            + (f": {h['detail']}" if h["detail"] else "") for ph, h in _halts(phases)]


def _revision_line(sid, s):
    rev = s["brief"]["revision"]
    accepted = any(a["revision"] == rev and a["result"] == "accepted" for a in s["record"].get("attempts", []))
    return f"- {sid} built at revision {rev}: latest revision " + ("accepted" if accepted else "not accepted")


def _revision_lines(phases):
    lines, notes = [], 0
    for ph in phases:
        lines += [_revision_line(sid, s) for sid, s in ph.stages.items() if s["brief"]["revision"] > 1]
        lines += [f"- {ph.id} {r['stage']} ({_who(r)}): {r['why'].removeprefix('Result: ') or 'unknown'}"
                  for r in ph.rec.get("runs", []) if r["stage"] in ("prepare", "revise")]
        notes += sum("at build:" in n for n in ph.notes)
    return lines + ([f"Build-time review notes: {notes}"] if notes else [])


def _pass_counts(ph, key, review):
    """'- 03 structure round 1 type, action, status: N' lines of one review file; record entries without pass are
    conformance round 1."""
    status = {f["index"]: f["status"] for f in ph.rec.get("findings", [])
              if (f.get("pass", "conformance"), f.get("round", 1)) == key}
    counts = Counter((f["type"], f["action"], status.get(i, "unknown")) for i, f in enumerate(review["findings"]))
    return [f"- {ph.id} {key[0]} round {key[1]} {t}, {a}, {s}: {n}" for (t, a, s), n in sorted(counts.items())]


def _shelved_counts(ph, key, review):
    """'- 03 structure round 1 type, action, shelved: N' lines of a review file a review restart shelved; the restart
    dropped its findings' status entries, so `shelved` stands where a status does."""
    counts = Counter((f["type"], f["action"]) for f in review["findings"])
    return [f"- {ph.id} {key[0]} round {key[1]} {t}, {a}, shelved: {n}" for (t, a), n in sorted(counts.items())]


def _finding_lines(phases):
    lines = []
    for ph in phases:
        for key, review in ph.shelved.items():
            lines += _shelved_counts(ph, key, review)
        for key, review in ph.reviews.items():
            lines += _pass_counts(ph, key, review)
        for sid, s in ph.stages.items():
            lines += [f"- {ph.id} {sid} allow {x['where']} {x['metric']} {x['value']}: {x['why']}"
                      for x in s["brief"].get("allow", [])]
    return lines


def _call_figures(x):
    tokens = "unknown" if x["tokens"] is None else f"{x['tokens']:.0f}"
    cost = "unknown" if x["cost"] is None else f"${x['cost']:.2f}"
    return f"{_who(x)}, tokens {tokens}, cost {cost}, {_span(x['seconds'])}"


def _verdict_counts(v):
    return f"keep {v['keep']}, cut {v['cut']}, remove {v['remove']}, keep rate {v['keep']}/{sum(v.values())}"


def _test_writer(w):
    if w is None:
        return "writer no call"
    skipped = ", ".join(x["outcome"] for x in w["skipped"]) or "none"
    return f"writer {_call_figures(w)}, written {w['written']}, skipped {skipped}, conventions {w['conventions']}"


def _test_reviewer(r):
    if r is None:
        return "reviewer no call, keep rate 0/0"
    return f"reviewer {_call_figures(r)}, {_verdict_counts(r['verdicts'])}"


def _test_plan_line(tests):
    """The plan's sums over the phases' test records (record.tests)."""
    writers = [t["writer"] for t in tests if t["writer"]]
    reviewers = [t["reviewer"] for t in tests if t["reviewer"]]
    verdicts = sum((Counter(r["verdicts"]) for r in reviewers), Counter())
    counts = (sum(w.get("calls", 1) for w in writers), len(reviewers))
    sums = [f"{label} {count} calls, "
            f"tokens {_total(found, 'tokens', '{:.0f}')}, cost "
            f"{_total(found, 'cost', '${:.2f}')}, seconds {_total(found, 'seconds', '{}')}"
            for label, count, found in zip(("writer", "reviewer"), counts, (writers, reviewers))]
    return (f"- Plan: {sums[0]}, written {sum(w['written'] for w in writers)}; {sums[1]}, "
            f"{_verdict_counts(verdicts)}")


def _test_lines(phases):
    # a phase no outcome names records tests with neither call; it has no figures to show
    tested = [ph for ph in phases if ph.rec.get("tests", {}).get("writer") or ph.rec.get("tests", {}).get("reviewer")]
    if not tested:
        return []
    lines = [f"- {ph.id} {_test_writer(ph.rec['tests']['writer'])}; {_test_reviewer(ph.rec['tests']['reviewer'])}"
             for ph in tested]
    return lines + [_test_plan_line([ph.rec["tests"] for ph in tested])]


def _feedback_lines(phases):
    return [f"- {where} {role} ({_who(x)}): {x['feedback']}" for role, where, x in calls(phases) if "feedback" in x]
