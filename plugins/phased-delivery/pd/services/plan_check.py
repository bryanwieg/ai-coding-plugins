"""Check a plan and render its plan.md and phase.md files."""

import collections
import fnmatch
import itertools
import json
import os
import re
from typing import NamedTuple

from pd.data.files import load_json
from pd.data.plan import is_outline, load_checked, outline_schema, read_plan_files, schema, stage_names
from pd.data.records import stage_status
from pd.data.settings import PLAN_LIMITS, load_settings
from pd.effects.system import Git, Runner
from pd.measure import LIMITS
from pd.render.plan import render_overview, render_phase
from pd.rules.case_limit import phase_limit
from pd.rules.citations import WHERE, norm
from pd.rules.items import LETTERS, item_problems, older_items, stage_items
from pd.rules.layers import layer_problems, outline_phase_problems, plan_only_problems
from pd.rules.plan import brief_items, flatten, is_curator_phase
from pd.rules.plan_checks import plan_problems, plan_size_problems, write_limit_problems
from pd.rules.pushback import answer_problems, held_evidence, pick_mix, pushback_problems
from pd.rules.stage_checks import (CODEY, phase_problems, problem, quote_messages, revision_problems,
                                   spec_number_problems, stage_problems, standalone_problems, strings)
from pd.rules.stage_shape import checks_none_problems
from pd.rules.tiers import stage_tiers
from pd.services.load import by_driver, dimensions
from pd.services.models import MODELS_TABLE, load_available, offered_rows
from pd.services.script_tests import script_tests
from pd.services.sources import over_limit_problems, params_problems, relocated, unlisted_types

LAYERED = 3  # a layered plan, which must answer its stages' load facts and routing candidates
FORMATS = (2, LAYERED)
FIXTURE = re.compile(r"(?:[\w.-]+/)*fixtures/[\w-]+(?:[./][\w-]+)*")  # a path under a fixtures folder
TEST_FILE = re.compile(r"\S+\.py(?=\s|$)")  # a test file a check names, without ::name


class Checked(NamedTuple):
    """A check's problems, the files it rendered, the documents whose quotes it checked, the plan's pick mix and the
    c items of the held routing candidates its routed outline stages leave open, each with its `stage`."""

    problems: list[dict]
    rendered: list[str]
    quotes: list[str]
    picks: dict = {}  # noqa: RUF012 -- read only
    items: list = []  # noqa: RUF012 -- read only


def check(plan_dir: str, repo: str, docs: dict[str, str | None], outline: bool, scope: str | None) -> Checked:
    """Check the plan against repo and docs and render it when clean.
    Raise OSError for a missing plan, unknown phase or unreadable spec or design."""
    return _checked(plan_dir, repo, docs, {"outline": outline, "scope": scope, "gate": False})


def check_outline_phase(plan_dir: str, repo: str, docs: dict[str, str | None], phase: str) -> Checked:
    """Check plan.json and the selected phase's outline, including load, routing and outcome coverage. No rendering."""
    return _checked(plan_dir, repo, docs, {"outline": False, "scope": phase, "gate": True})


def _checked(plan_dir, repo, docs, mode):
    """check's or, with mode's gate, check_outline_phase's result; mode holds outline and scope."""
    fmt, plan, loaded, raw = _opened(plan_dir, repo, docs)
    scope = mode["scope"]
    if plan and scope is not None and scope not in [ph["phase"] for ph in plan["phases"]]:
        raise OSError(f"phase {scope} is not a phase of the plan")
    if not plan:
        return Checked(loaded, [], sorted(raw))
    git = Git(repo, Runner())
    phases, found = _plan_checked(plan_dir, plan, {"git": git, "raw": raw, **mode, "layered": fmt == LAYERED})
    every = loaded + found + (layer_problems(plan, flatten(phases)) if fmt == LAYERED else [])
    problems = outline_phase_problems(plan, every, scope) if mode["gate"] else every
    clean = [n for n in _clean(phases, problems) if not mode["gate"] or n == scope]
    staged = with_tiers(plan_dir, with_loads(git, phases, clean))
    stages = flatten(staged)
    rendered = write(plan_dir, plan, staged, clean) if clean and not mode["gate"] else []
    return Checked(problems + pushback_problems(stages, fmt == LAYERED, scope, mode["gate"]), rendered, sorted(raw),
                   pick_mix(stages), _open_items(stages))


def _open_items(stages):
    """D5: the routed stages' held routing candidates that answer_problems finds open, as c items with their stage."""
    picked = [(sid, s) for sid, s in stages.items() if "step" in s]
    entries = itertools.chain.from_iterable(_open_candidates(sid, s) for sid, s in picked)
    return [{"id": f"{LETTERS['candidate']}{n}", "kind": "candidate", **e} for n, e in enumerate(entries, 1)]


def _open_candidates(sid, s):
    return [{"evidence": held_evidence(c, s["step"]), "rule": c, "file": "", "stage": sid}
            for c in s["held"] if answer_problems(sid, {**s, "held": [c]})]


def check_plan(plan_dir: str, repo: str, docs: dict[str, str | None]) -> Checked:
    """Check plan.json alone, reading no phase folder and rendering nothing; OSError as check."""
    fmt, plan, loaded, raw = _opened(plan_dir, repo, docs)
    if not plan:
        return Checked(loaded, [], sorted(raw))
    settings, found = _plan_settings(repo, plan_dir)
    params = list(itertools.chain.from_iterable(
        params_problems("plan.json", ph["phase"], ph, repo, settings["limits"]["params"]) for ph in plan["phases"]))
    own = (plan_only_problems(plan_problems(plan, {}, _present(repo, plan, {}), None, ""))
           + plan_size_problems(plan, {}, None, settings["plan_limits"]))
    contracts = layer_problems(plan, {}) if fmt == LAYERED else []
    readers = item_problems("plan.json", "readers", plan.get("readers", []), plan.get("reader_answers", []),
                            {"files": None, "checks": []})
    return Checked(_with_quotes(plan, own, {k: norm(v) for k, v in raw.items()}) + _plan_code(plan) + contracts
                   + readers + found + params + unlisted_types(plan, {}, Git(repo, Runner())), [], sorted(raw))


def _opened(plan_dir, repo, docs):
    """(plan.json's format, plan.json or None, its problems, the spec's and design's raw text)."""
    plan_path = os.path.join(plan_dir, "plan.json")
    if not os.path.exists(plan_path):
        raise OSError(f"missing {plan_path}")
    fmt = _plan_format(plan_path)
    if fmt not in FORMATS:
        # an older plan fails on every field that changed; one error says what to do instead
        current = " or ".join(map(str, FORMATS))
        msg = f'plan format {fmt}, current {current}: convert it as revising.md "Older plans" says'
        return fmt, None, [problem("plan.json", "/format", "format", msg)], {}
    plan, loaded = load_checked(plan_path, schema("plan"), "plan.json")
    named = {k: os.path.join(repo, v) for k, v in (plan or {}).get("docs", {}).items()}
    return fmt, plan, loaded, _read_docs({k: docs.get(k) or named.get(k) for k in ("spec", "design")})


def _clean(phases, problems):
    """The numbers of the phases with a phase.json and no error, none when plan.json has an error."""
    errors = [x["file"] for x in problems if x["level"] == "error"]
    if any(f.startswith("plan.json") for f in errors):
        return []
    return [ph["phase"] for ph, pj, _ in phases if pj and not any(f.startswith(ph["dir"] + "/") for f in errors)]


def _plan_format(path):
    """plan.json's format, 1 when it names none; a current one when it is not a JSON object, for load to report."""
    try:
        data = load_json(path)
    except ValueError:
        return LAYERED
    return data.get("format", 1) if isinstance(data, dict) else LAYERED


def _read_docs(paths):
    """Each named doc's raw text: the spec's inline code is gone once normalized."""
    raw = {}
    for k in [k for k, path in paths.items() if path]:
        try:
            with open(paths[k]) as f:
                raw[k] = f.read()
        except OSError as e:
            raise OSError(f"cannot read the {k}: {e}") from e
    return raw


def _plan_checked(plan_dir, plan, opts):
    """(the phases, the problems of a loaded plan: its phase and stage files, then the plan's and each stage's and
    phase's rules)."""
    git, outline = opts["git"], opts["outline"]
    repo = git.top
    schemas = (None if outline else schema("phase"), lambda path: _stage_schema(path, opts))
    loads = [_load_phase(plan_dir, ph, schemas) for ph in plan["phases"]]
    phases = [(ph, pj, found) for ph, ((pj, found), _) in zip(plan["phases"], loads)]
    stages = flatten(phases)
    loaded, settings = _plan_settings(repo, plan_dir)
    ctx = {**opts, "plan_dir": plan_dir, "decisions": plan["decisions"], **loaded,
           "docs": {k: norm(v) for k, v in opts["raw"].items()}, "bases": phase_bases(git, phases),
           "tracked": git.tracked(), "planned": {f["path"] for _, f in brief_items(stages, "files")}}
    build = _build(plan_dir)
    found = (plan_problems(plan, stages, _present(repo, plan, stages), opts["scope"], build.get("suite", ""))
             + write_limit_problems(plan, stages, opts["scope"], phase_limit(build))
             + plan_size_problems(plan, stages, opts["scope"], loaded["plan_limits"]))
    planned = _with_quotes(plan, found, ctx["docs"]) + _plan_code(plan) + unlisted_types(plan, stages, git)
    staged = itertools.chain.from_iterable(_stage_checked(sid, s, ctx) for sid, s in stages.items())
    phased = [phase_problems(f"{ph['dir']}/phase.json", pj["brief"], _foreign(ctx, ph["phase"])) for ph, pj, _ in phases if pj]
    briefless = outline or any(is_outline(s["brief"]) for s in stages.values())  # an outline holds no done_when yet
    return phases, (list(itertools.chain.from_iterable(found for _, found in loads)) + planned
                    + spec_number_problems(opts["raw"].get("spec", ""), stages, briefless) + settings + list(staged)
                    + list(itertools.chain.from_iterable(phased)))


def _stage_schema(path, opts):
    """The outline schema in outline mode or for a layered plan's stage file holding an outline, else the stage's."""
    return outline_schema() if opts["outline"] or (opts["layered"] and _holds_outline(path)) else schema("stage")


def _holds_outline(path):
    brief = _brief_of(path)
    return brief is not None and is_outline(brief)


def _brief_of(path):
    """The stage file's brief, None when it is not a JSON object holding one: load_checked reports it."""
    try:
        brief = load_json(path).get("brief")
    except (ValueError, AttributeError):
        return None
    return brief if isinstance(brief, dict) else None


def _stage_loaded(path, schema, file):
    """load_checked's result, a brief whose kept entries hold fact named old-format in place of its schema error,
    unless the stage is done."""
    data, found = load_checked(path, schema, file)
    kept = (_brief_of(path) or {}).get("kept")
    if not (isinstance(kept, list) and any(isinstance(x, dict) and "fact" in x for x in kept)):
        return data, found
    rest = [x for x in found if (x["where"], x["msg"]) != ("/brief", "unknown field 'kept'")]
    if not rest and stage_status(load_json(path)) == "done":  # a built brief is history: nothing answers it again
        return load_json(path), []
    old = problem(file, "/brief/kept", "old-format", "kept entries with fact are the old format; rerun the outline or "
                                                     "prepare to answer the brief's items in item_answers")
    return None, [old, *rest]


def _load_phase(plan_dir, ph, schemas):
    """((phase.json or None, {stage id: stage file}), problems); with no phase schema, the stage files only; schemas'
    second item gives a stage file's schema from its path."""
    pdir, num, name = os.path.join(plan_dir, ph["dir"]), ph["phase"], ph["dir"]
    if not os.path.isdir(pdir):
        return (None, {}), [problem(f"{name}/phase.json", "-", "missing", f"phase folder {name} not written yet")]
    phase_schema, stage_schema = schemas
    pj, problems = load_checked(os.path.join(pdir, "phase.json"), phase_schema, f"{name}/phase.json") \
        if phase_schema else (None, [])
    names = stage_names(pdir)
    missing = not names and not is_curator_phase(ph, {})
    empty = [problem(f"{name}/phase.json", "-", "missing", f"no stage files in {name}")] if missing else []
    strays = [problem(f"{name}/{n}", n[:-5], "id", f"stage {n[:-5]} is in the folder of phase {num}")
              for n in names if not n.startswith(num + ".")]
    loaded = {n[:-5]: _stage_loaded(os.path.join(pdir, n), stage_schema(os.path.join(pdir, n)), f"{name}/{n}")
              for n in names if n.startswith(num + ".")}
    stage_found = list(itertools.chain.from_iterable(found for _, found in loaded.values()))
    return (pj, {sid: s for sid, (s, _) in loaded.items() if s is not None}), problems + empty + strays + stage_found


def _plan_settings(repo, plan_dir):
    """({limits, plan_limits, rules: check_rules}, problems); the default limits and no rules when invalid."""
    try:
        s = load_settings(repo, plan_dir)
        return {"limits": {**LIMITS, **s["limits"]}, "plan_limits": s["plan_limits"], "rules": s["check_rules"]}, []
    except ValueError as e:
        found = problem(os.path.relpath(str(e).split(": ")[0], repo), "-", "settings", str(e))
        return {"limits": LIMITS, "plan_limits": PLAN_LIMITS, "rules": []}, [found]


def _present(repo, plan, stages):
    """The plan's file and existing paths that exist in repo."""
    plain = [m.group(1) if (m := WHERE.fullmatch(e["path"])) else e["path"] for e in plan["existing"]]
    paths = {f["path"] for _, f in brief_items(stages, "files")} | set(plain)
    return {p for p in paths if os.path.exists(os.path.join(repo, p))}


def _build(plan_dir):
    build_path = os.path.join(plan_dir, "build.json")
    return load_json(build_path) if os.path.exists(build_path) else {}


def _with_quotes(plan, found, docs):
    """found, plan_problems', with the plan's quote problems where plan-check reports them: the outcome sources'
    after the numbering problems, each decision's departs_from before that decision's departure and ref problems."""
    numbered = list(itertools.takewhile(lambda x: x["kind"] in ("id", "phase"), found))
    sources = itertools.chain.from_iterable(_quotes(x["id"], x["sources"], docs) for x in plan["outcomes"])
    placed, rest = numbered + list(sources), found[len(numbered):]
    for d in plan["decisions"]:
        # list() consumes the lambda in this iteration, while d is still this decision
        own = list(itertools.takewhile(lambda x: x["file"] == "plan.json" and x["where"] == d["id"]  # noqa: B023
                                       and x["kind"] in ("departure", "ref"), rest))
        departs = [d["departs_from"]] if d.get("departs_from") else []
        placed, rest = placed + _quotes(d["id"], departs, docs) + own, rest[len(own):]
    return placed + rest


def _quotes(where, sources, docs):
    msgs = itertools.chain.from_iterable(quote_messages(src, docs) for src in sources)
    return [problem("plan.json", where, "quote", m) for m in msgs]


def _plan_code(plan):
    texts = strings({k: plan[k] for k in ("size", "decisions", "outcomes")})
    return [problem("plan.json", path, "code", m.group(0)[:80]) for path, text in texts if (m := CODEY.search(text))]


def _foreign(ctx, phase):
    """The decision ids phase's file does not define: those of the decisions of other phases only."""
    return {x["id"] for x in ctx["decisions"] if "all" not in x["phases"] and phase not in x["phases"]}


def _stage_checked(sid, s, ctx):
    """Check revisions and live contracts, then apply the checks for the loaded brief's layer."""
    live = stage_status(s) != "done" and ctx["scope"] in (None, s["phase"])
    params = params_problems(s["file"], sid, s["brief"], ctx["git"].top, ctx["limits"]["params"]) if live else []
    revised = revision_problems(sid, s) + params
    if ctx["outline"]:
        return revised
    staged = {**s, "limits": ctx["limits"], "base": ctx["bases"][s["phase"]]}
    if is_outline(s["brief"]):
        own = standalone_problems(s["file"], sid, s["brief"], _foreign(ctx, s["phase"]))  # the brief keeps the outline's text
        return revised + (_load_problems(sid, staged, ctx)[1] if live else []) + own
    own = stage_problems(sid, s, _foreign(ctx, s["phase"]), ctx["docs"])
    repo_found = _repo_problems(sid, staged, ctx) if live else []
    basis, load_cites = _load_problems(sid, staged, ctx) if live else ([], [])
    items = _item_problems(sid, staged, ctx) if live and ctx["layered"] else []
    return (revised + _kinds(own, {"length", "tests", "quote"}) + repo_found + _kinds(own, {"code"}) + basis
            + _kinds(own, {"load", "load-pattern"}) + load_cites + items + _kinds(own, {"standalone"}))


def _item_problems(sid, s, ctx):
    found = _item_found(sid, s, ctx)
    return [{**f, "level": "warning"} for f in found] if older_items(s["record"].get("items", [])) else found


def _item_found(sid, s, ctx):
    b = s["brief"]
    if "item_answers" not in b:
        return [problem(s["file"], sid, "item-answers", f"stage {sid}: item_answers is required in a layered plan's "
                                                        "brief; answer each listed item by its id")]
    dims = dimensions(b, ctx["git"], s["base"] or "HEAD", by_driver(s))
    items = draft_items(ctx["plan_dir"], b, s["record"].get("items", []), dims, ctx["rules"])
    scope = {"files": [f["path"] for f in b["files"]], "checks": b["checks"]}
    return item_problems(s["file"], sid, items, b["item_answers"], scope)


def draft_items(plan_dir: str, brief: dict, listed: list[dict], dims: dict, rules: list[dict]) -> list[dict]:
    """A brief draft's items: the listed ones plus those the draft adds, numbered after them, as the brief gate checks
    its item_answers against them."""
    return listed + _added(listed, listed_items(plan_dir, brief, dims, rules))


def _added(listed, draft):
    """The draft's items whose kind, rule and file no listed item has, numbered after the listed ones of their kind
    (D1), so a listed id never changes between the listing and the gate."""
    known = {(i["kind"], i["rule"], i["file"]) for i in listed}
    taken = collections.Counter(i["kind"] for i in listed)
    added = []
    for i in [i for i in draft if (i["kind"], i["rule"], i["file"]) not in known]:
        taken[i["kind"]] += 1
        added.append({**i, "id": f"{LETTERS[i['kind']]}{taken[i['kind']]}"})
    return added


def _kinds(found, kinds):
    return [x for x in found if x["kind"] in kinds]


def _repo_problems(sid, s, ctx):
    """Check the live brief's citations, commands, script tests and existing code limits."""
    b, file = s["brief"], s["file"]
    cites = [problem(file, f"{sid}/context/code_read", "cite", msg)
             for msg in (_cite_msg(x, s, ctx["git"]) for x in b["context"]["code_read"]) if msg]
    whole = [TEST_FILE.findall(cmd) if "pytest" in cmd and " -k " not in f"{cmd} " else [] for cmd in b["checks"]]
    scoped = [problem(file, sid, "checks-scope", f"check runs all of {', '.join(w)}; select the stage's tests with "
                                                 "::name or -k") for w in whole if w]
    tests = [problem(file, sid, kind, f"{', '.join(missed)} mention {what}; add each to files (the stage edits or "
                                         "deletes the test), to checks (a command naming it runs it) or to unrun_tests "
                                         "with its reason: names_another_file or cannot_run_on_gate_host")
             for kind, what, missed in script_tests(b, ctx) if missed]
    return (cites + scoped + tests + _unrun_rules(sid, s, ctx["rules"]) + _unlisted_fixtures(sid, s, ctx)
            + over_limit_problems(sid, s, ctx["git"]) + ([] if ctx["gate"] else checks_none_problems(sid, s)))


def _unrun_rules(sid, s, rules):
    """A problem for each check rule matching a file the stage creates or edits whose tests no check runs."""
    b = s["brief"]
    paths = [f["path"] for f in b["files"] if f["action"] != "delete"]
    unrun = [r for r in rules if not any(r["tests"] in cmd for cmd in b["checks"])]
    found = []
    for r in unrun:
        matched = [p for p in paths if fnmatch.fnmatch(p, r["files"])]
        found += [problem(s["file"], sid, "checks", f"{p} matches check rule {r['files']}; a check must run "
                                                    f"{r['tests']}") for p in matched]
    return found


def _unlisted_fixtures(sid, s, ctx):
    """A fixtures/ path the brief names that no stage lists and the repository lacks: the gate rejects it unlisted."""
    known = ctx["planned"] | set(ctx["tracked"])
    named = {m for _, text in strings({k: v for k, v in s["brief"].items() if k != "checks"})
             for m in FIXTURE.findall(text)}
    return [problem(s["file"], sid, "fixture", f"{p} is named but in no stage's files; list it where it is created")
            for p in sorted(named) if not any(f"/{p}/" in f"/{k}/" for k in known)]


def _cite_msg(x, s, git):
    """The citation's problem, or None when its shows words are found; the line numbers are only hints."""
    cite, shows = x["where"], x["shows"]
    m = WHERE.fullmatch(cite.strip().strip("`"))
    if not m:
        return f"{cite!r} is not path:line or path:start-end"
    if relocated(git, s["base"], cite, shows, [f["path"] for f in s["brief"]["files"]]) is not None:
        return None
    if not os.path.exists(os.path.join(git.top, m.group(1))):
        return f"{m.group(1)}: no such file"
    return f"{cite} does not show {shows!r}; copy shows exactly from the cited lines, one run of their words"


def _load_problems(sid, s, ctx):
    """(the model_basis warning or nothing, the load's citation problems) of a stage still to build."""
    b, file = s["brief"], s["file"]
    if "load" not in b:
        # a load problem is an error kind, but this one is a warning
        basis = {"file": file, "where": sid, "kind": "load", "level": "warning",
                 "msg": "model_basis is converted to load; write load facts instead"}
        return ([basis] if "model_basis" in b else []), []
    cited = [c for c in [b["load"]["pattern"], *b["load"]["relies_on"]] if c]
    msgs = [_cite_msg(x, s, ctx["git"]) for x in cited]
    return [], [problem(file, f"{sid}/load", "cite", msg) for msg in msgs if msg]


def check_phase(plan_dir: str, repo: str, phase: str) -> tuple[int, list[str]]:
    """The exit and the printed lines of a check of the plan limited to phase."""
    try:
        checked = check(plan_dir, repo, {"spec": None, "design": None}, False, phase)
    except OSError as e:
        return 2, [str(e)]
    found = summary(checked)
    return (1 if found["errors"] else 0), [json.dumps(x) for x in checked.problems] + [json.dumps({"summary": found})]


def summary(checked: Checked) -> dict:
    """The summary line plan-check prints after the problems: needs lines count as neither errors nor warnings."""
    levels = [x["level"] for x in checked.problems]
    return {"errors": levels.count("error"), "warnings": levels.count("warning"), "rendered": checked.rendered,
            "quotes_checked": checked.quotes, "picks": checked.picks}


def phase_bases(git: Git, phases: list[tuple[dict, dict | None, dict]]) -> dict[str, str | None]:
    """Each phase's start_commit, else HEAD; None for each outside a git repository."""
    try:
        now = git.head()
    except RuntimeError:
        now = None
    return {ph["phase"]: now and ((pj or {}).get("record", {}).get("start_commit") or now) for ph, pj, _ in phases}


def with_loads(git: Git, phases: list[tuple[dict, dict, dict]], nums: list[str]) -> list:
    """The phases, each stage of those in nums with dims, its load dimensions at its phase's base."""
    bases = phase_bases(git, phases)
    return [(ph, pj, _with_dims(git, bases[ph["phase"]] or "HEAD", found) if ph["phase"] in nums else found)
            for ph, pj, found in phases]


def _with_dims(git, base, found):
    return {sid: {**s, "dims": dimensions(s["brief"], git, base, by_driver(s))} for sid, s in found.items()}


def with_tiers(plan_dir: str, phases: list) -> list:
    """The phases with picks per offered tool and each routed stage's load facts and candidates."""
    rows = _offered(plan_dir)
    if not rows:
        return phases
    return [(ph, pj, stage_tiers(rows, found)) for ph, pj, found in phases]


def _offered(plan_dir):
    """Rows by tool, in available-file order, for tools offering a standard row."""
    path = os.path.join(plan_dir, "models-available.json")
    try:
        entries = load_available(path)["tools"]
    except ValueError:
        return {}
    rows = {}
    for entry in entries:
        tool = entry["tool"]
        try:
            rows[tool] = offered_rows(path, MODELS_TABLE, tool)
        except ValueError:
            continue
    return rows


def listed_items(plan_dir: str, brief: dict, dims: dict, rules: list[dict]) -> list[dict]:
    """The items of a stage with brief and dims on the rows with_tiers routes on, with the check rules; no k or c item
    when the plan folder offers no standard row."""
    rows = next(iter(_offered(plan_dir).values()), [])
    return stage_items(rows, brief, dims, rules)


def write(plan_dir: str, plan: dict, phases: list, nums: list[str]) -> list[str]:
    """Write phase.md of the phases in nums, each stage of those with dims, then plan.md; the names written,
    relative to plan_dir."""
    stages = flatten(phases)
    texts = {f"{ph['dir']}/phase.md": render_phase(ph, pj, found, plan, stages)
             for ph, pj, found in phases if ph["phase"] in nums}
    texts["plan.md"] = render_overview(plan, phases, stages)
    for name, text in texts.items():
        with open(os.path.join(plan_dir, name), "w") as f:
            f.write(text)
    return list(texts)


def render_plan(plan_dir: str) -> list[str]:
    """Re-render plan.md and every phase.md from the JSON as it is, without checks; the paths written."""
    plan, phases = read_plan_files(plan_dir)
    git = Git(plan_dir, Runner())
    top = Git(git.toplevel() or plan_dir, Runner())
    nums = [ph["phase"] for ph in plan["phases"]]
    names = write(plan_dir, plan, with_tiers(plan_dir, with_loads(top, phases, nums)), nums)
    return [os.path.join(plan_dir, n) for n in names]

