from collections import Counter
import functools
import glob
import itertools
import os
import re
from typing import NamedTuple

from pd.data import files
from pd.data.plan import RecordedPhase, stage_names
from pd.effects.models import USAGE_KEYS
from pd.effects.system import Runner
from pd.render.assess import calls, planning_calls, record_sections, sheet
from pd.render.planning import run_line
from pd.rules.pushback import pick_name
from pd.rules.stamps import seconds_of
from pd.services.assess_load import load_lines
from pd.services.models import MODELS_TABLE, offered_rows
from pd.services.review_fix import NAMES, REVIEW_FILE
from pd.services.run_plan import REVIEWS
from pd.services.stats import work_report

WINDOWS = ("Planning", "Build session")
REVIEWER = ("Architecture reviewer directions", "Outline reviewer directions", "architecture-reviewer.md",
            "outline-reviewer.md")  # a plan review's first user message names one
# a log records its working folder in these entries, these fields and this text: that is no mention of the plan
CONTEXT_ENTRIES = ("session_meta", "turn_context", "world_state")
FOLDER_FIELDS = ("cwd", "backgroundCwdHint", "runtime_workspace_roots")
FOLDER_TEXT = re.compile(r"(?s:<(cwd|workspace_roots)>.*?</\1>)|AGENTS\.md instructions for [^\\\n]*")
# no path goes on to the left; a string may itself hold JSON, with an escape such as \n there that ends in a letter
PATH_START = r"(?:(?<![\w./~+%$})-])|(?<=\\[nrt])|(?<=file://))"
# no name goes on to the right: plan.other is another folder, while the dot of "see plan." ends a sentence
PATH_END = r"(?!~|[.+%@]*[\w-])"
# where JSON holds JSON an escape has several backslashes; to start with \+ would make the search 10 times slower
UNICODE_ESCAPES = re.compile(r"\\u[0-9a-fA-F]{4}(?:\\+u[0-9a-fA-F]{4})*")


class _Unit(NamedTuple):
    """A session's requests in one window, or one subagent file's, with the file's lines. start is the file's first
    counted timestamp, None for a session's own transcript."""

    window: str
    session: str
    sub: str | None
    start: str | None
    kept: list[dict]
    lines: list[tuple[str, dict | None]]


class _PlanNames(NamedTuple):
    absolute_path: str
    relative_path: str
    absolute: re.Pattern
    relative: re.Pattern
    repo: str


def read_recorded(plan_dir: str) -> tuple[dict, list[RecordedPhase]]:
    """(plan.json, each phase with its records) without schema checks, a missing phase folder or file read as empty;
    OSError or ValueError on an unreadable plan.json."""
    plan = files.load_json(os.path.join(plan_dir, "plan.json"))
    return plan, [_recorded_phase(plan_dir, entry) for entry in plan["phases"]]


def _recorded_phase(plan_dir, entry):
    pdir = os.path.join(plan_dir, entry["dir"])
    pj_path = os.path.join(pdir, "phase.json")
    pj = files.load_json(pj_path) if os.path.isfile(pj_path) else {"brief": {}, "record": {}}
    stages = {n[:-5]: files.load_json(os.path.join(pdir, n)) for n in stage_names(pdir)} if os.path.isdir(pdir) else {}
    reviews = {key: files.load_json(os.path.join(pdir, n)) for key, n in NAMES.items()
               if os.path.isfile(os.path.join(pdir, n))}
    return RecordedPhase(entry["phase"], entry["name"], entry["dir"], pj["record"], pj["brief"].get("notes", []),
                         stages, reviews, _shelved(pdir))


def _shelved(pdir):
    """{(pass, round, n): review file} of the review files the phase's restart n shelved, as shelve names them."""
    found = {}
    for name in sorted(os.listdir(pdir)) if os.path.isdir(pdir) else []:
        numbered = REVIEW_FILE.fullmatch(name)
        key = numbered and next((k for k, n in NAMES.items() if name == f"{n[:-5]}-{numbered.group(1)}.json"), None)
        if key:
            found[(*key, int(numbered.group(1)))] = files.load_json(os.path.join(pdir, name))
    return found


def planning_lines(phases: list[RecordedPhase], plan_dir: str, repo: str, logs: tuple[str, str],
                   planning: dict | None) -> list[str]:
    """logs is (transcripts, codex_sessions), the folders searched for sessions that name plan_dir; a session counts
    from its first mention that _qualifies. planning is planning.json's content or None: its reviews are headless calls
    no transcript holds as a subagent."""
    transcripts, codex_sessions = logs
    absolute = os.path.abspath(plan_dir)
    names = _plan_names(absolute, repo)
    found = glob.glob(os.path.join(transcripts, "**", "*.jsonl"), recursive=True)
    sessions = sorted({_session_of(p) for p in found if _may_name(_read_text(p), names)})
    logged = [_session_files(session) for session in sessions] + _codex_reads(codex_sessions, names)
    read = [r for r in logged if any(_names_plan(lines, names) for lines in r.values())]
    if not read:
        return [f"unknown: no transcript under {transcripts} or Codex log under {codex_sessions} names {absolute}"]
    window = functools.partial(_window, *_build_span(phases))
    skipped = sum(map(_skipped, read))
    units = list(itertools.chain.from_iterable(
        _session_units(r, names, window) for r in read))
    reviews = _review_lines(units, names) if planning is None else _planned_reviews(planning["runs"])
    lines = [*itertools.chain.from_iterable(_window_lines(units, w) for w in WINDOWS), *reviews]
    return lines[1:] + ([f"skipped lines: {skipped}"] if skipped else [])


def _plan_names(absolute, repo):
    relative = os.path.relpath(absolute, os.path.abspath(repo))
    patterns = [f"{PATH_START}{p}{PATH_END}" for p in (re.escape(absolute), rf"(?:\./)?{re.escape(relative)}")]
    return _PlanNames(absolute, relative, *map(re.compile, patterns), os.path.realpath(repo))


def _may_name(text, names):
    """A quick test on raw JSON: decoding every line of the logs is too slow. It may say yes to text without the plan,
    as it drops every backslash, so that no other escape hides a path."""
    plain = _decoded(text).replace("\\", "")
    return any(p.replace("\\", "") in plain for p in (names.absolute_path, names.relative_path))


def _decoded(text):
    """text with its \\uXXXX escapes decoded."""
    return UNICODE_ESCAPES.sub(
        lambda m: bytes.fromhex(re.sub(r"\\+u", "", m[0])).decode("utf-16-be", "replace"), text)


def _strings(value):
    """The keys and strings in a log entry, the FOLDER_FIELDS left out."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        kept = {k: v for k, v in value.items() if k not in FOLDER_FIELDS}
        return [*kept, *itertools.chain.from_iterable(map(_strings, kept.values()))]
    return list(itertools.chain.from_iterable(map(_strings, value))) if isinstance(value, list) else []


def _qualifies(raw, e, names):
    """The relative path names this plan only when the entry's working folder is the repository or inside it."""
    if not (e and _may_name(raw, names)) or e.get("type") in CONTEXT_ENTRIES:
        return False
    said = FOLDER_TEXT.sub("", _decoded("\n".join(_strings(e))))
    if names.absolute.search(said):
        return True
    cwd = e.get("cwd")
    if not (cwd and names.relative.search(said)):
        return False
    return os.path.commonpath([names.repo, os.path.realpath(cwd)]) == names.repo


def _names_plan(lines, names):
    return any(_qualifies(raw, e, names) for raw, e in lines)


def _build_span(phases):
    """(first recorded start, last recorded end) in seconds, both None before any call."""
    timed = [x for _, _, x in calls(phases) if "started" in x]
    start = min((seconds_of(x["started"]) for x in timed), default=None)
    end = max((seconds_of(x["started"]) + x["seconds"] for x in timed if "seconds" in x), default=start)
    return start, end


def _window(start, end, stamp):
    """None after the build."""
    t = seconds_of(stamp[:19] + "Z")
    if start is None or t < start:
        return "Planning"
    return "Build session" if t <= end else None


def _read_text(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def _read_transcript(path):
    """(raw line, entry or None when the line is not a JSON object) of each non-empty line."""
    return [(line, files.json_object(line)) for line in _read_text(path).splitlines() if line.strip()]


def _skipped(read):
    return sum(e is None for _, e in itertools.chain.from_iterable(read.values()))


def _session_of(path):
    """The main transcript of path: itself, or <session>.jsonl for <session>/subagents/*.jsonl."""
    parent = os.path.dirname(path)
    return os.path.dirname(parent) + ".jsonl" if os.path.basename(parent) == "subagents" else path


def _session_files(session):
    """The session's own transcript comes first."""
    subs = sorted(glob.glob(os.path.join(session[:-len(".jsonl")], "subagents", "*.jsonl")))
    return {p: _read_transcript(p) for p in [session, *subs] if os.path.isfile(p)}


def _dig(value, *keys):
    """value[k1][k2]... through dicts, None where a step is not a dict or lacks the key."""
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def _codex_logs(directory):
    """{path: (first line's session_meta payload or {}, text)} of every Codex log under directory."""
    logs = {}
    for path in sorted(glob.glob(os.path.join(directory, "**", "*.jsonl"), recursive=True)):
        text = _read_text(path)
        first = files.json_object(text.split("\n", 1)[0]) or {}
        meta = first.get("payload") if first.get("type") == "session_meta" else None
        logs[path] = (meta if isinstance(meta, dict) else {}, text)
    return logs


def _codex_reads(directory, names):
    """One {path: lines} per session, the user's log first, then its subagents' logs; the driver's own codex exec logs
    are not sessions."""
    logs = _codex_logs(directory)
    reads = []
    for path, (meta, _) in logs.items():
        if meta and meta.get("originator") != "codex_exec" and not _parent_of(meta):
            subs = [p for p, (m, _) in logs.items() if meta.get("id") and _parent_of(m) == meta["id"]]
            session = {p: logs[p] for p in [path, *subs]}
            if any(_may_name(text, names) for _, text in session.values()):
                reads.append({p: _read_codex(p, m.get("cwd")) for p, (m, _) in session.items()})
    return reads


def _parent_of(meta):
    return _dig(meta, "source", "subagent", "thread_spawn", "parent_thread_id")


def _read_codex(path, cwd):
    """_read_transcript's lines of a Codex log, each entry with cwd as a Claude one has, each token_usage_record
    followed by its request as a Claude assistant entry, which _requests, _tokens_of and _window_lines count
    unchanged."""
    lines = _read_transcript(path)
    turns = {e["payload"].get("turn_id"): e["payload"] for _, e in lines
             if e and e.get("type") == "turn_context" and isinstance(e.get("payload"), dict)}
    read = []
    for raw, e in lines:
        read.append((raw, e and {**e, "cwd": cwd}))
        if e and e.get("type") == "token_usage_record" and isinstance(e.get("payload"), dict):
            read.append(("", _codex_request(e, turns.get(e["payload"].get("turn_id")) or {})))
    return read


def _codex_request(e, turn):
    usage = _dig(e, "payload", "usage") or {}
    cached = usage.get("cached_input_tokens") or 0
    counts = (max((usage.get("input_tokens") or 0) - cached, 0), usage.get("output_tokens") or 0, cached,
              usage.get("cache_write_input_tokens") or 0)
    return {"type": "assistant", "timestamp": e.get("timestamp"), "requestId": e["payload"].get("response_id"),
            "effort": turn.get("effort"), "message": {"model": turn.get("model"), "usage": dict(zip(USAGE_KEYS, counts))}}


def _first_stamp(lines, since):
    return next((e["timestamp"] for _, e in lines if e and (e.get("timestamp") or "") >= since), None)


def _naming(lines, names):
    return [e["timestamp"] for raw, e in lines if e and e.get("timestamp") and _qualifies(raw, e, names)]


def _session_units(read, names, window):
    mentions = list(itertools.chain.from_iterable(_naming(lines, names) for lines in read.values()))
    if not mentions:
        return []
    first = min(mentions)
    session = next(iter(read))
    units = []
    for path, lines in read.items():
        kept = [e for e in _requests(lines) if e["timestamp"] >= first]
        if path == session:
            units += [_Unit(w, session, None, None, _within(kept, w, window), lines) for w in WINDOWS]
        elif (start := _first_stamp(lines, first)) and window(start):
            units.append(_Unit(window(start), session, path, start, kept, lines))
    return units


def _within(kept, w, window):
    return [e for e in kept if window(e["timestamp"]) == w]


def _requests(lines):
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


def _tokens_of(e):
    return sum(e["message"]["usage"].get(k) or 0 for k in USAGE_KEYS)


def _window_lines(units, w):
    group = [u for u in units if u.window == w and (u.sub or u.kept)]
    head = ["", f"### {w}", ""]
    if not group:
        return [*head, "None."]
    requested = list(itertools.chain.from_iterable(u.kept for u in group))
    taken = [e["timestamp"] for e in requested]
    started = [u.start for u in group if u.sub]
    stamps = sorted(taken + started)
    rows = Counter()
    for u in group:
        source = "session" if u.sub is None else "subagent " + os.path.basename(u.sub)[:-len(".jsonl")]
        for e in u.kept:
            rows[(source, e["message"].get("model") or "unknown", e.get("effort") or "default")] += _tokens_of(e)
    return [*head, f"- Sessions: {len({u.session for u in group})}, subagent files: {sum(bool(u.sub) for u in group)}",
            f"- From {stamps[0]} to {stamps[-1]}", "", "| Source | Model | Effort | Tokens |", "|---|---|---|---|",
            *(f"| {s} | {m} | {f} | {n} |" for (s, m, f), n in rows.items())]


def _review_lines(units, names):
    subs = sorted((u for u in units if u.sub), key=lambda u: u.start)
    found = [r for r in (_plan_review(u, names) for u in subs) if r]
    return ["", f"Plan reviews: {len(found)} rounds", *(f"{i}. {r}" for i, r in enumerate(found, 1))]


def _planned_reviews(runs):
    found = [x for x in runs if x["layer"] in REVIEWS and x.get("step") != "check"]
    return ["", f"Plan reviews: {len(found)} rounds", *(f"{i}. {run_line(x)}" for i, x in enumerate(found, 1))]


def _plan_review(unit, names):
    """None when the unit's subagent does not review this plan."""
    path, kept, lines = unit.sub, unit.kept, unit.lines
    asked = next((raw for raw, e in lines if e and e.get("type") == "user"), "")
    if not (any(r in asked for r in REVIEWER) and _names_plan(lines, names)):
        return None
    meta_path = path[:-len(".jsonl")] + ".meta.json"
    meta = files.load_json(meta_path) if os.path.isfile(meta_path) else {}
    model = meta.get("model") or (kept[0]["message"].get("model") if kept else None) or "unknown"
    effort = meta.get("effort") or (kept[0].get("effort") if kept else None) or "default"
    return (f"{path}: {meta.get('description', 'unknown')}, {model} {effort}, "
            f"tokens {sum(map(_tokens_of, kept))}, {_final_verdict(lines)}")


def _texts(e):
    message = e.get("message") if e and e.get("type") == "assistant" else None
    blocks = (message.get("content") or []) if isinstance(message, dict) else []
    return [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]


def _final_verdict(lines):
    texts = list(itertools.chain.from_iterable(_texts(e) for _, e in lines))
    found = re.findall(r"^Verdict:.*$", texts[-1], re.MULTILINE) if texts else []
    return found[-1] if found else "unknown"


def work_text(phases: list[RecordedPhase], repo: str) -> str | None:
    """The work report from the first start commit to the plan's latest commit, so later plans stay out; None before a
    start."""
    started = [ph.rec["start_commit"] for ph in phases if ph.rec.get("start_commit")]
    if not started:
        return None
    ours = _commits(phases)
    last = _latest(repo, ours) if ours else started[0]
    return work_report(repo, f"{started[0]}..{last}")[0].rstrip()


def _commits(phases):
    found = []
    for ph in phases:
        stages = [s["record"] for s in ph.stages.values()]
        tried = itertools.chain.from_iterable(r.get("attempts", []) for r in stages)
        found += [ph.rec.get("built")]
        found += [a["commit"] for a in tried]
        found += [r.get("commit") for r in stages]
    return [c for c in found if c]


def _latest(repo, commits):
    """The latest of commits by git's topological order; RuntimeError with git's message when git fails."""
    r = Runner().run(["git", "-C", repo, "rev-list", "-n", "1", "--topo-order", *commits], repo)
    if r.code:
        raise RuntimeError(f"git rev-list: {r.err.strip()}")
    return r.out.strip()


def fact_sheet(plan_dir: str, repo: str, transcripts: str, codex_sessions: str) -> str:
    """OSError or ValueError on an unreadable plan.json."""
    plan, phases = read_recorded(plan_dir)
    planning_path = os.path.join(plan_dir, "planning.json")
    planning = files.load_json(planning_path) if os.path.isfile(planning_path) else None
    planned = planning["runs"] if planning else []
    bodies = [*record_sections(plan, phases, planned),
              planning_lines(phases, plan_dir, repo, (transcripts, codex_sessions), planning),
              planning_calls(planning, phases, _built_picks(plan_dir)), load_lines(plan_dir, phases, repo)]
    return sheet(plan["description"], bodies, work_text(phases, repo))


def _built_picks(plan_dir):
    """{(tool, tool model, effort): pick name} of the rows the plan's models-available.json offers; none when it is missing
    or offers no standard row of the plugin's models.json."""
    rows = []
    for tool in ("claude-code", "codex"):
        try:
            found = offered_rows(os.path.join(plan_dir, "models-available.json"), MODELS_TABLE, tool)
            rows.extend((tool, r) for r in found)
        except ValueError:
            continue
    return {(tool, r["tool_model"], r["effort"]): pick_name(r) for tool, r in rows}
