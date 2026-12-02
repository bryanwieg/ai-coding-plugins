#!/usr/bin/env python3
"""Check a phased plan written as JSON and render its plan.md and phase.md files.

Usage:
  plan-check.py PLAN_DIR [--repo DIR] [--spec FILE] [--design FILE] [--outline] [--phase NN]
  plan-check.py PLAN_DIR --packet NN.n
  plan-check.py PLAN_DIR --pack NN.n[,NN.m...] --base COMMIT [--repo DIR]

The plan is PLAN_DIR/plan.json (plan.schema.json: outcomes, cross-phase
decisions, existing interfaces, phases) and, per phase, a folder NN-name
holding phase.json (phase.schema.json) and one NN.n.json per stage
(stage.schema.json). Each of those has a `brief`, written by planning and
revising, and a `record`, written by the build scripts. The field guides in
skills/plan-in-phases say how to fill them. This script checks what can be
checked without judgment and renders PLAN_DIR/plan.md and, for each phase
whose JSON is clean, NN-name/phase.md. --outline checks plan.json and the
outline fields of the stage files only, and renders nothing.

The checks that compare a brief with the repository apply to stages still to
build: file actions to stages with no commit, code citations and score
minimums also to reopened ones; --phase NN limits them to that phase. A brief that changed since an
attempt built it needs a higher `revision`.

--packet prints the stage packet, the only plan text a builder is given: the
phase's role, why, how, before, after and test budget; then Decisions
(every decision of plan.json), Assumptions and Notes (the phase's), and
Outcomes (each outcome the stage's outcome tests name, with its check); then
the stage's brief as phase.md shows it, except that an outcome test's line
adds the test's own proves text after the outcome's observable. It checks and renders nothing; exit 2 for an unknown stage.

--pack prints the context pack of those stages: each code_read citation's
lines as they are now in --repo, with 3 lines around them, found again by
their shows words when they moved since --base; and the citations it cannot
find. It checks and renders nothing; exit 2 for an unknown stage.

--spec and --design default to the paths plan.json names in `docs`, relative
to --repo, which defaults to the current directory.

Output: one JSON line per problem, {"file", "where", "kind", "msg", "level"},
then a summary line. level "error" must be fixed; "warning" is reported for
the planner to judge. Exit codes: 0 no errors; 1 errors; 2 bad usage or a
missing or unreadable file.
"""

import ast
import functools
import hashlib
import importlib.util
import itertools
import json
import os
import re
import subprocess
import sys

SKILL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "plan-in-phases")
MEASURES = "JRCKPVS"
SHAPE_MAX = {"function": 200, "class": 200, "error": 200, "test-helper": 200, "config": 300,
             "event": 300, "cli": 300, "format": 400, "route": 500, "other": 200}
LIMITS = {"behaviour": 8, "done_when": 6, "out_of_scope": 5}
CODE_READ_MAX, DESIGN_MAX, GOAL_MAX, SENTENCES_MAX = 8, 4, 250, 6
WEIGHTS = {"under 30": 1, "30-150": 2, "over 150": 5}  # an edited file's; a created or deleted file weighs half
STAGE_BUDGET = 8
FORMAT = 2
STAGE_FILE = re.compile(r"^\d\d\.\d+\.json$")
OUTLINE = ["revision", "title", "order", "files", "provides", "uses"]
TESTY = re.compile(r"(^|/)tests?/|(^|/)test_|\.test\.|::test_")
TEST_ENDINGS = ("_test.go", "_test.py", "conftest.py")
CODEY = re.compile(r"```|`[^`\n]*(?:==|!=|\bis (?:not )?None\b|\breturn\b|\.get\(|\bfor \w+ in\b|\bif\b|\belse\b|\+=)[^`\n]*`")
WHERE = re.compile(r"(?:\./)?([\w./-]+):(\d+)(?:-(\d+))?")
PLAN_IDS = re.compile(r"\b[CD]\d{1,3}\b")
WARNINGS = {"checks-scope", "code", "length", "other", "order-hint", "over-limit", "script-tests", "spec-numbers"}
NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.]\d)")  # 10 but not 100 or v10
TEST_FILE = re.compile(r"\S+\.py(?=\s|$)")  # a test file a check names, without ::name
LEVELS = ["skeleton", "interfaces", "internals", "integration", "docs"]
PACK_CAP = 80000  # characters of a context pack
OMITTED = ["omitted (over the cap)"]
UNIT_MAX = 150  # lines of a function, class or section an excerpt widens to; a longer one would crowd out the rest


# ---- a small JSON Schema subset (the plugin's scripts use the standard library only)

TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None),
         "integer": int, "number": (int, float)}


def is_type(data, name):
    # a bool is an int in Python, not in JSON
    return isinstance(data, TYPES[name]) and (name == "boolean" or not isinstance(data, bool))


def is_test(path):
    return TESTY.search(path) is not None or path.endswith(TEST_ENDINGS)


def validate(data, schema, root=None, path=""):
    root = root or schema
    if "$ref" in schema:
        schema = root["definitions"][schema["$ref"].split("/")[-1]]
    out = []
    t = schema.get("type")
    if t and not any(is_type(data, name) for name in ([t] if isinstance(t, str) else t)):
        wanted = "an integer" if t == "integer" else t if isinstance(t, str) else " or ".join(t)
        return [(path, f"must be {wanted}, got {type(data).__name__}")]
    if is_type(data, "number") and (data < schema.get("minimum", data) or data > schema.get("maximum", data)):
        out.append((path, f"{data} is outside {schema.get('minimum')}..{schema.get('maximum')}"))
    if "enum" in schema and data not in schema["enum"]:
        out.append((path, f"{data!r} is not one of {schema['enum']}"))
    if "pattern" in schema and isinstance(data, str) and not re.search(schema["pattern"], data):
        out.append((path, f"{data!r} does not match {schema['pattern']}"))
    if isinstance(data, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in data:
                out.append((path, f"missing {k!r}"))
        extra = schema.get("additionalProperties")
        for k, v in data.items():
            if k in props:
                out += validate(v, props[k], root, f"{path}/{k}")
            elif extra is False:
                out.append((path, f"unknown field {k!r}"))
            elif isinstance(extra, dict):
                out += validate(v, extra, root, f"{path}/{k}")
    if isinstance(data, list):
        if len(data) < schema.get("minItems", 0):
            out.append((path, f"needs at least {schema['minItems']} items"))
        for i, v in enumerate(data):
            out += validate(v, schema.get("items", {}), root, f"{path}/{i}")
    return out


# ---- helpers

def norm(t):
    for a, b in (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'), ("—", "-"), ("–", "-")):
        t = t.replace(a, b)
    return re.sub(r"\s+", " ", re.sub(r"[`*_]", "", t)).strip().lower()


def quote_found(q, text):
    parts = [norm(x) for x in re.split(r"\.\.\.|…", q)]
    return any(parts) and all(x in text for x in parts if x)


def stage_lines(brief):
    """The stage's lines bucket: its own, else the bucket of its non-test files' summed midpoints."""
    if "lines" in brief:
        return brief["lines"]
    total = sum({"under 30": 15, "30-150": 90, "over 150": 200}[f["lines"]]
                for f in brief["files"] if not TESTY.search(f["path"]))
    return "under 30" if total < 30 else "30-150" if total <= 150 else "over 150"


def tier(mb):
    total = sum(mb[m] for m in MEASURES)
    t, why = ("small" if total <= 3 else "middle" if total <= 8 else "top"), ""
    if t == "small" and not (all(mb[m] == 0 for m in "JKSPV") and mb["C"] <= 1):
        t, why = "middle", "small only for mechanical stages"
    if t == "middle" and 2 in mb.values():
        t, why = "middle+", "middle with a measure at 2"
    return total, t, why


def hardest(mb):
    """A top stage of the most extreme complexity (a total of 12 or more, or risk K2): the one routed to top+."""
    total, t, _ = tier(mb)
    return t == "top" and (total >= 12 or mb["K"] == 2)


def strings(x, path=""):
    if isinstance(x, str):
        yield path, x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from strings(v, f"{path}/{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from strings(v, f"{path}/{i}")


def brief_hash(brief):
    return hashlib.sha256(json.dumps(brief, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def stage_files(pdir):
    return sorted((n for n in os.listdir(pdir) if STAGE_FILE.match(n)),
                  key=lambda n: [int(x) for x in n[:-5].split(".")])


def flatten(phases):
    # every stage of the plan in build order: id -> its file's content, phase number and file name
    return {sid: {**s, "phase": ph["phase"], "file": f"{ph['dir']}/{sid}.json"}
            for ph, _, found in phases for sid, s in found.items()}


def build_order(stages):
    # the stage ids of one phase in the order their `order` fields give, ties by stage number;
    # a predecessor outside the phase counts as built, and a cycle's stages come last for the order check
    def pred(sid):
        m = re.match(r"(?:after|parallel with) (\d\d\.\d+)", stages[sid]["brief"]["order"])
        return m.group(1) if m and m.group(1) in stages else None
    order, rest = [], sorted(stages, key=lambda sid: [int(x) for x in sid.split(".")])
    while rest:
        nxt = next((sid for sid in rest if pred(sid) is None or pred(sid) in order), None)
        if nxt is None:
            return order + rest
        order, rest = order + [nxt], [sid for sid in rest if sid != nxt]
    return order


def build_positions(stages):
    # global build position per stage, in build order; a parallel stage shares its partner's position
    ordered = [sid for ph in dict.fromkeys(s["phase"] for s in stages.values())
               for sid in build_order({k: s for k, s in stages.items() if s["phase"] == ph})]
    pos, n = {}, 0
    for sid in ordered:
        s = stages[sid]
        m = re.match(r"parallel with (\d\d\.\d+)", s["brief"]["order"])
        if m and m.group(1) in pos:
            pos[sid] = pos[m.group(1)]
        else:
            n += 1
            pos[sid] = n
    return pos


def levels(kind):
    # (first, last) index in LEVELS of a stage kind such as skeleton+interfaces
    parts = kind.split("+")
    return LEVELS.index(parts[0]), LEVELS.index(parts[-1])


def earlier_kind(dep, b):
    # dep's kind starts at an earlier level than b's; False when either has no kind
    return bool(dep.get("kind") and b.get("kind")) and levels(dep["kind"])[0] < levels(b["kind"])[0]


def registry(stages):
    # the contracts the stages provide, each with its provider and the stages whose `uses` name it
    return [{**c, "provided_by": sid, "users": [u for u, x in stages.items() if c["name"] in x["brief"]["uses"]]}
            for sid, s in stages.items() for c in s["brief"]["provides"]]


def outcome_rows(stages):
    tests = [(sid, t) for sid, s in stages.items() for t in s["brief"].get("tests", []) if t["kind"] == "outcome"]
    turned_on = {t["test"].strip("`"): sid for sid, t in tests if t["action"] == "turns on"}
    return [{"outcome": t["outcome"], "test": t["test"].strip("`"), "written_in": sid,
             "passes_from": turned_on.get(t["test"].strip("`"), sid)}
            for sid, t in tests if t["action"] == "writes" and "outcome" in t]


def stage_status(s):
    rec = s["record"]
    attempts = rec.get("attempts", [])
    if not rec.get("commit"):
        return "in progress" if attempts else "planned"
    built = max((a["revision"] for a in attempts if a["commit"] == rec["commit"]), default=s["brief"]["revision"])
    return "reopened" if s["brief"]["revision"] > built else "done"


def phase_status(record, stages):
    if record.get("built"):
        return f"built {record['built']}"
    halt = record.get("halt")
    if halt:
        return f"halted: {halt['reason']}"
    states = {sid: stage_status(s) for sid, s in stages.items()}
    if all(x == "planned" for x in states.values()):
        return "planned"
    return f"in progress (stages done: {', '.join(k for k, x in states.items() if x == 'done') or 'none'})"


class Report:
    def __init__(self):
        self.items = []

    def add(self, file, where, kind, msg):
        self.items.append({"file": file, "where": where, "kind": kind, "msg": msg,
                           "level": "warning" if kind in WARNINGS else "error"})

    def errors(self, prefix=""):
        return [x for x in self.items if x["level"] == "error" and x["file"].startswith(prefix)]


# ---- the whole plan: plan.json and what the stage files say to each other

def check_plan(plan, stages, repo, docs, scope, outline, suite, r):
    F = "plan.json"
    pos = build_positions(stages)
    for group, prefix in (("outcomes", "O"), ("decisions", "D")):
        ids = [x["id"] for x in plan[group]]
        if ids != [f"{prefix}{i}" for i in range(1, len(ids) + 1)]:
            r.add(F, group, "id", f"ids must run {prefix}1..{prefix}{len(ids)} in order")
    nums = [ph["phase"] for ph in plan["phases"]]
    if nums != [f"{i:02d}" for i in range(1, len(nums) + 1)]:
        r.add(F, "phases", "id", f"phases must be numbered 01..{len(nums):02d} in build order, got {nums}")
    if [ph["kind"] == "docs" for ph in plan["phases"]] != [False] * (len(nums) - 1) + [True]:
        r.add(F, "phases", "phase", "the last phase, and no other, must have kind docs")
    for ph in plan["phases"]:
        if not ph["dir"].startswith(ph["phase"] + "-"):
            r.add(F, ph["phase"], "id", f"dir {ph['dir']} does not start with {ph['phase']}-")
    for x in plan["outcomes"]:
        for s in x["sources"]:
            check_quote(F, x["id"], s, docs, r)
    for x in plan["decisions"]:
        if x.get("departs_from"):
            check_quote(F, x["id"], x["departs_from"], docs, r)
            if x.get("user_answer") is None:
                r.add(F, x["id"], "departure", "departs from the spec or design: set user_answer to given or assumed")
        for p in x["phases"]:
            if p != "all" and p not in nums:
                r.add(F, x["id"], "ref", f"names phase {p}, which does not exist")
    created = {}
    for sid, s in stages.items():
        for f in s["brief"]["files"]:
            if f["action"] == "create":
                created.setdefault(f["path"], sid)
    contracts = registry(stages)
    names = [c["name"] for c in contracts] + [e["name"] for e in plan["existing"]]
    for name in sorted({n for n in names if names.count(n) > 1}):
        r.add(F, name, "registry", f"{name}: more than one provider; a name in uses must resolve to exactly one "
              "stage's provides or one existing entry")
    for e in plan["existing"]:
        m = WHERE.fullmatch(e["path"])
        path = m.group(1) if m else e["path"]
        if not os.path.exists(os.path.join(repo, path)):
            r.add(F, e["name"], "ref", f"{e['name']}: existing path {path} not found")
    for c in contracts:
        w, G = c["provided_by"], stages[c["provided_by"]]["file"]
        if not c["users"] and not [u for u in c["used_by"] if c["kind"] == "test-helper" or not TESTY.search(u)]:
            r.add(G, w, "internal", f"{c['name']}: no stage uses it and no user outside the plan other than tests; "
                  "that is internal: leave it out and state what tests observe as behaviour")
        for u in c["users"]:
            if pos[w] >= pos[u]:
                r.add(G, w, "order", f"{c['name']}: provided by {w}, used by {u}, which is not built after it")
        if len(c["shape"]) > SHAPE_MAX[c["kind"]]:
            r.add(G, w, "shape", f"{c['name']}: shape is {len(c['shape'])} chars > {SHAPE_MAX[c['kind']]} for {c['kind']}")
        if c["kind"] == "other":
            r.add(G, w, "other", f"{c['name']}: kind other" + ("" if c.get("other_reason") else " without other_reason"))
    listed = list(pos)  # build order
    written = {t["test"].strip("`") for s in stages.values() for t in s["brief"].get("tests", [])
               if t["kind"] == "outcome" and t["action"] == "writes"}
    for sid, s in stages.items():
        b, G = s["brief"], s["file"]
        paths = {f["path"] for f in b["files"]}
        for name in b["uses"]:
            if name not in names:
                r.add(G, sid, "ref", f"uses {name!r}, which no stage provides and existing does not list")
        if not s["record"].get("commit") and scope in (None, s["phase"]):
            for f in b["files"]:
                exists = os.path.exists(os.path.join(repo, f["path"]))
                if f["action"] == "create" and exists:
                    r.add(G, sid, "files", f"creates {f['path']}, which already exists")
                if f["action"] != "create" and not exists and not (
                        f["path"] in created and pos[created[f["path"]]] < pos[sid]):
                    r.add(G, sid, "files", f"{f['action']}s {f['path']}, which does not exist and no earlier stage creates")
        if stage_status(s) != "done":
            weight = sum(WEIGHTS[f["lines"]] / (1 if f["action"] == "edit" else 2) for f in b["files"])
            if weight > STAGE_BUDGET:
                r.add(G, sid, "size", f"stage {sid} weighs {weight:g} > the budget {STAGE_BUDGET}; split it")
            if suite and suite in b.get("checks", []):
                r.add(G, sid, "checks", f"stage {sid} checks run build.json's suite, which runs once per phase; "
                      "run only the stage's tests")
        m = re.match(r"(?:after|parallel with) (\d\d\.\d+)", b["order"])
        if m and m.group(1) not in stages:
            r.add(G, sid, "order", f"order names {m.group(1)}, which is not a stage")
        elif m and listed.index(m.group(1)) >= listed.index(sid):
            r.add(G, sid, "order", f"order names {m.group(1)}, which is built after {sid}")
        elif m:
            dep = stages[m.group(1)]["brief"]
            shared = paths & {f["path"] for f in dep["files"]}
            if b["order"].startswith("parallel") and shared:
                r.add(G, sid, "parallel", f"shares {sorted(shared)} with parallel stage {m.group(1)}")
            if (b["order"].startswith("after") and not shared and not earlier_kind(dep, b)
                    and not {c["name"] for c in dep["provides"]} & set(b["uses"])):
                r.add(G, sid, "order-hint", f"ordered after {m.group(1)} but uses none of its contracts and shares "
                      "no file; if nothing else needs it first, order it after the stage it does depend on or in parallel")
        for t in b.get("tests", []):
            if t["kind"] == "outcome" and t["action"] == "writes" and "outcome" not in t:
                r.add(G, sid, "tests", f"outcome test {t['test']} needs the id of its outcome in `outcome`")
            if t["kind"] == "outcome" and t["action"] == "turns on" and t["test"].strip("`") not in written:
                r.add(G, sid, "ref", f"turns on {t['test']}, which no stage writes")
    # depends_on must equal the earlier phases whose contracts the phase's stages use; docs lists every work phase
    provider = {c["name"]: stages[c["provided_by"]]["phase"] for c in contracts}
    uses = [(sid, s["phase"], name, provider[name]) for sid, s in stages.items()
            for name in s["brief"]["uses"] if name in provider]
    works = [ph["phase"] for ph in plan["phases"] if ph["kind"] != "docs"]
    declared = {ph["phase"]: ph["depends_on"] for ph in plan["phases"]}
    for sid, n, name, p in uses:
        if p < n and p not in declared.get(n, []):
            r.add(stages[sid]["file"], sid, "depends",
                  f"uses {name} from phase {p}, which phase {n}'s depends_on does not list")
    for ph in plan["phases"]:
        n, deps = ph["phase"], ph["depends_on"]
        if ph["kind"] == "docs":
            if sorted(deps) != sorted(works):
                r.add(F, n, "depends", f"docs phase depends_on must list every work phase {works}, got {deps}")
            continue
        for d in deps:
            if d >= n:
                r.add(F, n, "depends", f"depends_on names phase {d}, which is not earlier than {n}")
            elif d not in {p for _, m, _, p in uses if m == n}:
                r.add(F, n, "depends", f"depends_on names phase {d}, but no stage of phase {n} uses its contracts")
    if plan["size"]["verdict"] != "quick":
        check_kinds(plan, stages, pos, r)
    rows = outcome_rows(stages)
    known = {x["id"] for x in plan["outcomes"]}
    if not outline:  # tests are not an outline field
        for x in sorted(known - {t["outcome"] for t in rows}):
            r.add(F, x, "coverage", f"outcome {x} has no outcome test")
    for t in rows:
        G = stages[t["written_in"]]["file"]
        if t["outcome"] not in known:
            r.add(G, t["test"], "ref", f"outcome {t['outcome']} is not in outcomes")
        if pos[t["written_in"]] > pos[t["passes_from"]]:
            r.add(G, t["test"], "order", f"written in {t['written_in']}, after it must pass ({t['passes_from']})")
    for path, text in strings({k: plan[k] for k in ("size", "decisions", "outcomes")}):
        if CODEY.search(text):
            r.add(F, path, "code", CODEY.search(text).group(0)[:80])



def check_kinds(plan, stages, pos, r):
    # full plans only: every stage has a kind, docs exactly in the docs phase, and within a phase
    # no stage starts at a level earlier than the last level of a stage built before it
    phase_kind = {ph["phase"]: ph["kind"] for ph in plan["phases"]}
    for sid, s in stages.items():
        kind, G, pk = s["brief"].get("kind"), s["file"], phase_kind[s["phase"]]
        if kind is None:
            r.add(G, sid, "kind", "a stage of a full plan needs a kind")
        elif (pk == "docs") != (kind == "docs"):
            r.add(G, sid, "kind", f"kind {kind} in a {pk} phase: kind docs belongs to the docs phase, and only it")
        else:
            later = [p for p, x in stages.items() if x["phase"] == s["phase"] and pos[p] < pos[sid]
                     and x["brief"].get("kind") and levels(x["brief"]["kind"])[1] > levels(kind)[0]]
            if later:
                r.add(G, sid, "order", f"kind {kind} is built after {', '.join(later)}, of a later level; "
                      f"within a phase stage kinds follow the order {', '.join(LEVELS[:4])}")

def check_quote(file, where, src, docs, r):
    if src["doc"] not in docs:
        return
    if len(norm(src["quote"])) < 8:
        r.add(file, where, "quote", f"quote {src['quote']!r} is too short to locate; copy the words that matter")
    elif not quote_found(src["quote"], docs[src["doc"]]):
        r.add(file, where, "quote", f"not found in the {src['doc']}: {src['quote'][:100]!r}; copy it exactly, or "
              "mark the words as a paraphrase without quoting them")


def check_cite(file, where, cite, shows, repo, r):
    m = WHERE.fullmatch(cite.strip().strip("`"))
    if not m:
        r.add(file, where, "cite", f"{cite!r} is not path:line or path:start-end")
        return
    try:
        lines = open(os.path.join(repo, m.group(1)), errors="replace").read().splitlines()
    except OSError:
        r.add(file, where, "cite", f"{m.group(1)}: no such file")
        return
    lo, hi = int(m.group(2)), int(m.group(3) or m.group(2))
    if lo < 1 or hi < lo or hi > len(lines):
        r.add(file, where, "cite", f"{cite}: the file has {len(lines)} lines")
    elif shows is not None and norm(shows) not in norm(" ".join(lines[max(0, lo - 3):hi + 2])):
        r.add(file, where, "cite", f"{cite} does not show {shows!r}; cite the lines that do")


# ---- phase.json and the stage files

def check_revision(sid, s, r):
    revs, rev = s["record"].get("revisions", {}), s["brief"]["revision"]
    bad = [n for n in revs if not n.isdecimal()]
    if bad:
        r.add(s["file"], sid, "revision", f"stage {sid}: revisions keys {bad} are not revision numbers")
    if str(rev) in revs and revs[str(rev)] != brief_hash(s["brief"]):
        r.add(s["file"], sid, "revision", f"stage {sid}: the brief changed since revision {rev} was built; raise revision")
    elif any(int(n) > rev for n in revs if n.isdecimal()):
        r.add(s["file"], sid, "revision", f"stage {sid}: revision {rev} is lower than a revision already built")


def check_standalone(F, where, data, ids, r):
    for path, text in strings(data):
        m = next((m for m in PLAN_IDS.finditer(text) if m.group(0) in ids), None)
        if m:
            r.add(F, where + path, "standalone", f"uses the plan.json id {m.group(0)}, which the phase file does not "
                  "define; name the decision instead")
        if ".plan/" in text:
            r.add(F, where + path, "standalone", "cites the .plan folder; the phase file must stand alone")


def check_phase(F, brief, ids, r):
    check_standalone(F, "", brief, ids, r)
    for k in ("before", "after"):
        n = len(re.findall(r"[.!?](?:\s|$)", brief[k]))
        if n > SENTENCES_MAX:
            r.add(F, k, "length", f"{k} has {n} sentences > {SENTENCES_MAX}")


def check_stage(sid, s, ids, repo, docs, scope, shared, r):
    b, F = s["brief"], s["file"]
    if len(b["goal"]) > GOAL_MAX:
        r.add(F, sid, "length", f"goal is {len(b['goal'])} chars > {GOAL_MAX}")
    for f, n in LIMITS.items():
        if len(b[f]) > n:
            r.add(F, sid, "length", f"{f} has {len(b[f])} items > {n}")
    if len(b["context"]["code_read"]) > CODE_READ_MAX:
        r.add(F, sid, "length", f"code_read has {len(b['context']['code_read'])} items > {CODE_READ_MAX}")
    if len(b["context"]["design"]) > DESIGN_MAX:
        r.add(F, sid, "length", f"design has {len(b['context']['design'])} items > {DESIGN_MAX}")
    for t in b["tests"]:
        if t["kind"] == "unit" and not t.get("why_unit"):
            r.add(F, sid, "tests", f"unit test {t['test']} needs why_unit")
    for x in b["context"]["design"]:
        check_quote(F, f"{sid}/context/design", x, docs, r)
    if stage_status(s) != "done" and scope in (None, s["phase"]):
        for x in b["context"]["code_read"]:
            check_cite(F, f"{sid}/context/code_read", x["where"], x["shows"], repo, r)
        # a built stage's score is not checked: raising it would need a new revision and a rebuild
        check_score(F, sid, b, sid in shared, r)
        check_scope(F, sid, b, repo, r)
        sibling("over_limit").add_problems(sid, s, repo, r)
    for path, text in strings({k: v for k, v in b.items() if k != "checks"}):
        if not (path.startswith("/provides") and path.endswith("/shape")) and CODEY.search(text):
            r.add(F, sid + path, "code", CODEY.search(text).group(0)[:80])
    check_standalone(F, sid, b, ids, r)


def check_scope(F, sid, b, repo, r):
    """Warn a check that runs pytest on whole test files: a stage runs its own tests, the suite the rest."""
    for cmd in b["checks"]:
        whole = TEST_FILE.findall(cmd) if "pytest" in cmd and " -k " not in f"{cmd} " else []
        if whole:
            r.add(F, sid, "checks-scope", f"check runs all of {', '.join(whole)}; select the stage's tests with ::name or -k")
    missed = script_tests(repo, b)
    if missed:
        r.add(F, sid, "script-tests", f"{', '.join(missed)} mention an edited file; add them to files or checks")


def script_tests(repo, b):
    """Tracked test files naming a non-test file the stage edits, named by neither its files nor its checks."""
    names = {os.path.basename(f["path"]) for f in b["files"] if f["action"] == "edit" and not is_test(f["path"])}
    # outside a git repository ls-files prints nothing, so there are no tracked tests
    tracked = subprocess.run(["git", "-C", repo, "ls-files", "-z"], capture_output=True, text=True).stdout.split("\0")
    named = {f["path"] for f in b["files"]}
    checks = "\0".join(b["checks"])
    candidates = [t for t in tracked if names and is_test(t) and t not in named and t not in checks]
    return sorted(t for t in candidates if os.path.isfile(os.path.join(repo, t))
                  and re.search("|".join(map(re.escape, names)), open(os.path.join(repo, t), errors="replace").read()))


def check_spec_numbers(spec, stages, outline, r):
    """Warn a number of the spec's tables or inline code that no brief's behaviour, tests or done_when holds."""
    if outline:  # an outline's briefs hold no behaviour, tests or done_when yet
        return
    cells = [line for line in spec.splitlines() if line.lstrip().startswith("|")]
    wanted = set(NUMBER.findall(" ".join(cells + re.findall(r"`([^`\n]+)`", spec))))
    briefs = [s["brief"] for s in stages.values()]
    held = set(NUMBER.findall(" ".join(t for p, t in strings(briefs) if p.split("/")[2] in ("behaviour", "tests", "done_when"))))
    for n in sorted(wanted - held, key=float):
        r.add("plan.json", "spec", "spec-numbers", f"the spec's {n} is in no brief's behaviour, tests or done_when")


def read_docs(paths):
    """Each named doc's raw text: the spec's inline code is gone once normalized."""
    raw = {}
    for k in [k for k, path in paths.items() if path]:
        try:
            raw[k] = open(paths[k]).read()
        except OSError as e:
            raise OSError(f"cannot read the {k}: {e}") from e
    return raw


def check_score(F, sid, b, shared, r):
    # the minimums model-selection.md "Score the task" names
    paths = {f["path"] for f in b["files"]} | {x["where"].strip().strip("`").split(":")[0]
                                             for x in b["context"]["code_read"]}
    deletes = any(f["action"] == "delete" for f in b["files"]) or any(t["action"] == "deletes" for t in b["tests"])
    minimums = [("C", 2, "it provides a contract another stage uses", shared),
                ("V", 2, "it has no checks", not b["checks"]),
                ("R", 2 if len(paths) > 10 else 1, f"its files and citations name {len(paths)} paths", len(paths) > 3),
                ("K", 1, "it deletes a file or a test", deletes)]
    for m, least, why, applies in minimums:
        if applies and b["model_basis"][m] < least:
            r.add(F, sid, "score", f"{m} is {b['model_basis'][m]}, below the minimum {least}: {why}")


# ---- rendering

def bullets(items, fmt):
    return [f"- {fmt(x)}" for x in items] or ["none"]


def contract_lines(sid, brief, contracts, existing):
    mine = [f"- {c['kind']} `{c['name']}` (provides; {', '.join(c['users'] + c['used_by'])}): {c['shape']}"
            for c in contracts if c["provided_by"] == sid]
    sources = {**{e["name"]: {**e, "provided_by": f"existing, `{e['path']}`"} for e in existing},
               **{c["name"]: c for c in contracts}}
    used = [f"- {c['kind']} `{c['name']}` (uses; {c['provided_by']}): {c['shape']}"
            for c in (sources[n] for n in brief["uses"] if n in sources)]
    return mine + used or ["none"]


def phase_rows(found, stages):
    return [t for t in outcome_rows(stages) if t["written_in"] in found or t["passes_from"] in found]


def render_stage(sid, s, plan, stages, proves):
    # the stage's section of phase.md, also the body of its packet
    b = s["brief"]
    c = b["context"]
    L = ["", f"## {sid} {b['title']}".rstrip(), "", f"Goal: {b['goal']}", f"Kind: {b.get('kind', '-')}", "", "Context:"]
    ctx = [f"- Builds on {x['source']}: {x['what']}" for x in c["builds_on"]]
    ctx += [f"- `{x['where']}`: {x['fact']}" for x in c["code_read"]]
    ctx += [f"- {x['doc'].capitalize()}, {x['section']}: \"{x['quote']}\"" for x in c["design"]]
    L += ctx or ["none"]
    L += ["", "Contracts:"] + contract_lines(sid, b, registry(stages), plan["existing"])
    L += ["", "Files:"] + bullets(b["files"], lambda x: f"`{x['path']}` ({x['action']}"
                                     + (f", {x['lines']}" if "lines" in x else "") + f"): {x['role']}")
    L += ["", "Behaviour:"] + bullets(b["behaviour"], lambda x:
          f"Given {x['given']}, when {x['when']}, then {x['then'].rstrip('.')}.")
    L += ["", "External inputs:"] + bullets(b["external_inputs"], lambda x:
          f"{x['source']}: {x['check']}; on failure, {x['on_failure']}")
    L += ["", "Tests:"] + bullets(b["tests"], lambda x:
          f"{x['action']} `{x['test'].strip('`')}` ({x['kind']}): "
          + (proves.get(x["test"].strip("`"), x["proves"]) if x["kind"] == "outcome" else x["proves"])
          + (f" (unit because: {x['why_unit']})" if x.get("why_unit") else ""))
    L += ["", "Done when:"] + bullets(b["done_when"], str)
    L += ["", "Checks:"] + bullets(b["checks"], lambda x: f"`{x}`")
    L += ["", "Out of scope:"] + bullets(b["out_of_scope"], str)
    total, t, why = tier(b["model_basis"])
    L += ["", "Model basis: " + " ".join(f"{m}{b['model_basis'][m]}" for m in MEASURES)
          + f" = {total} -> {t}" + (f" (override: {why})" if why else "")]
    return L


def render_phase(ph, pj, found, plan, stages):
    num, d = ph["phase"], pj["brief"]
    outcomes = {x["id"]: x["observable"] for x in plan["outcomes"]}
    rows = phase_rows(found, stages)
    proves = {t["test"]: outcomes.get(t["outcome"], t["outcome"]) for t in rows}
    L = [f"# Phase {num}: {ph['name']}", "",
         "Implement with the implement-in-phases skill; do not build from this file",
         "without it. Model tiers map to models in [models.md](../models.md).",
         f"Status: {phase_status(pj['record'], found)}", f"Before: {d['before']}", f"After: {d['after']}", "",
         f"Role: {d['role']}", f"Why: {d['why']}", f"How: {d['how']}", "", "## Assumptions"]
    L += bullets(d["assumptions"], lambda a: f"{a['status'].capitalize()}: {a['text']} ({a['evidence']})")
    if plan["size"]["verdict"] == "quick":
        L += ["", "## Size", "", "Quick plan:"] + bullets(plan["size"]["evidence"], str)
    L += ["", "## Outcome tests", f"Budget: {d['test_budget']}", "",
          "| Outcome | Test | Written in | Passes from |", "| --- | --- | --- | --- |"]
    L += [f"| {proves[t['test']]} | `{t['test']}` | {t['written_in']} | {t['passes_from']} |" for t in rows]
    L += ["", "## Stages", "", "| Stage | Goal | Tier | Order | Status | Kind |", "| --- | --- | --- | --- | --- | --- |"]
    L += [f"| {sid} | {s['brief']['goal']} | {tier(s['brief']['model_basis'])[1]} | {s['brief']['order']} | "
          f"{stage_status(s)} | {s['brief'].get('kind', '-')} |" for sid, s in found.items()]
    for sid, s in found.items():
        L += render_stage(sid, s, plan, stages, proves)
    notes = list(d["notes"])
    for x in plan["decisions"]:
        if "all" in x["phases"] or num in x["phases"]:
            line = f"{x['text']} Reason: {x['reason']}"
            if x.get("departs_from"):
                src = x["departs_from"]
                tag = "Assumed (user unavailable)" if x.get("user_answer") == "assumed" else "User's answer"
                line = f"{tag}, departs from the {src['doc']} ({src['section']}: \"{src['quote']}\"): {line}"
            notes.append(line)
    L += ["", "## Notes"] + bullets(notes, str)
    return "\n".join(L) + "\n"


def render_overview(plan, phases, stages):
    L = [f"# Plan: {plan['description']}", "",
         "Rendered by plan-check.py from plan.json and the stage files; never edited by hand.", "",
         f"Goal: {plan['goal']}", f"Why: {plan['why']}", "", "## Outcomes"]
    L += bullets(plan["outcomes"], lambda x: f"{x['id']} {x['title']}: {x['observable']} Check: {x['how_to_check']}")
    L += ["", "## Decisions"] + bullets(plan["decisions"], lambda x:
          f"{x['id']} (phases {', '.join(x['phases'])}): {x['text']} Reason: {x['reason']}")
    L += ["", "## Contracts"] + bullets(registry(stages), lambda c:
          f"{c['kind']} `{c['name']}` (provided by {c['provided_by']}; used by "
          f"{', '.join(c['users'] + c['used_by']) or 'none'}): {c['shape']}")
    L += ["", "## Existing interfaces"] + bullets(plan["existing"], lambda e:
          f"{e['kind']} `{e['name']}` (`{e['path']}`; used by "
          f"{', '.join(u for u, s in stages.items() if e['name'] in s['brief']['uses']) or 'none'}): {e['shape']}")
    L += ["", "## Phases", "", "| Phase | Kind | Status |", "| --- | --- | --- |"]
    L += [f"| [{ph['phase']} {ph['name']}]({ph['dir']}/phase.md) | {ph['kind']} | "
          f"{phase_status((pj or {}).get('record', {}), found)} |" for ph, pj, found in phases]
    # a pair is independent with no depends_on path either way and no file in common
    reach = {}
    for ph, _, _ in phases:
        reach[ph["phase"]] = set(ph["depends_on"]).union(*(reach[d] for d in ph["depends_on"]))
    files = {ph["phase"]: {f["path"] for s in found.values() for f in s["brief"]["files"]} for ph, _, found in phases}
    nums = [ph["phase"] for ph, _, _ in phases]
    L += ["", "## Independent phases"] + bullets(
        [f"{a} and {b}" for i, a in enumerate(nums) for b in nums[i + 1:]
         if a not in reach[b] and not files[a] & files[b]], str)
    return "\n".join(L) + "\n"


def write(plan_dir, plan, phases, nums):
    # writes phase.md for the phases in nums, then plan.md; returns the names written, relative to plan_dir
    stages = flatten(phases)
    texts = {f"{ph['dir']}/phase.md": render_phase(ph, pj, found, plan, stages)
             for ph, pj, found in phases if ph["phase"] in nums}
    texts["plan.md"] = render_overview(plan, phases, stages)
    for name, text in texts.items():
        with open(os.path.join(plan_dir, name), "w") as f:
            f.write(text)
    return list(texts)


def read_plan(plan_dir):
    # (plan.json, [(its phase entry, phase.json, {stage id: stage file})]) as they are, without checks
    plan = read_json(os.path.join(plan_dir, "plan.json"))
    return plan, [(ph, read_json(os.path.join(plan_dir, ph["dir"], "phase.json")),
                   {n[:-5]: read_json(os.path.join(plan_dir, ph["dir"], n))
                    for n in stage_files(os.path.join(plan_dir, ph["dir"]))}) for ph in plan["phases"]]


def packet(plan_dir, sid):
    """The stage packet, the only plan text a builder is given, or None for an unknown stage."""
    plan, phases = read_plan(plan_dir)
    stages = flatten(phases)
    for _, pj, found in phases:
        if sid in found:
            d = pj["brief"]
            outcomes = {x["id"]: x["observable"] for x in plan["outcomes"]}
            own = {t["test"].strip("`"): t["proves"] for t in found[sid]["brief"]["tests"] if t["kind"] == "outcome"}
            named = {t["test"]: t["outcome"] for t in outcome_rows(stages) if t["test"] in own}
            # only the packet adds the test's own proves text, so phase.md keeps the observable alone
            proves = {t: f"{outcomes.get(o, o)}; the test proves: {own[t]}" for t, o in named.items()}
            head = [f"Role: {d['role']}", f"Why: {d['why']}", f"How: {d['how']}",
                    f"Before: {d['before']}", f"After: {d['after']}", f"Test budget: {d['test_budget']}"]
            head += ["", "Decisions:"] + bullets(plan["decisions"], lambda x:
                     f"{x['id']}: {x['text']} Reason: {x['reason']}")
            head += ["", "Assumptions:"] + bullets(d["assumptions"], lambda a:
                     f"{a['status'].capitalize()}: {a['text']} ({a['evidence']})")
            head += ["", "Notes:"] + bullets(d["notes"], str)
            head += ["", "Outcomes:"] + bullets([x for x in plan["outcomes"] if x["id"] in named.values()],
                                                lambda x: f"{x['id']} {x['observable']} Check: {x['how_to_check']}")
            return "\n".join(head + render_stage(sid, found[sid], plan, stages, proves)) + "\n"
    return None


def match_starts(lines, shows, width):
    # indexes of the lines on which the shows words begin within `width` lines
    s = norm(shows)
    return [i for i in range(len(lines))
            if s in norm(" ".join(lines[i:i + width])) and s not in norm(" ".join(lines[i + 1:i + width]))]


def excerpt(repo, base, where, shows):
    """(path, first line, last line, the file's lines) of a citation as the file is now, or None when not found."""
    m = WHERE.fullmatch(where.strip().strip("`"))
    path, lo, hi = m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))
    try:
        lines = open(os.path.join(repo, path), errors="replace").read().splitlines()
    except OSError:
        return None
    width = hi - lo + 5
    now = match_starts(lines, shows, width)
    if not now:
        return None
    old = subprocess.run(["git", "-C", repo, "show", f"{base}:./{path}"],
                         capture_output=True, text=True, errors="replace")
    start = max(0, lo - 3)
    then = [start + j for j in match_starts(old.stdout.splitlines()[start:hi + 2], shows, width)] \
        if old.returncode == 0 else []
    if then:
        # the range shifts by as far as the shows line moved, so the line keeps its offset in it
        was = min(then, key=lambda j: abs(j - lo + 1))
        first = lo + min(now, key=lambda i: abs(i - was)) - was
    else:
        first = min(now, key=lambda i: abs(i - lo + 1)) + 1
    a, b = max(1, first - 3), min(len(lines), first + hi - lo + 3)
    u = unit(path, lines, first) or (a, b)
    return path, min(a, u[0]), max(b, u[1]), lines


def unit(path, lines, line):
    """(first, last) of the innermost Python function or class, or the Markdown section, holding line; None if none fits."""
    if path.endswith(".py"):
        try:
            tree = ast.parse("\n".join(lines))
        except (SyntaxError, ValueError):
            return None
        found = max(((n.lineno, n.end_lineno) for n in ast.walk(tree)
                     if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                     and n.lineno <= line <= n.end_lineno), default=None)
    elif path.endswith(".md"):
        # a '#' line inside a code fence is not a heading
        fenced = list(itertools.accumulate((t.lstrip().startswith(("```", "~~~")) for t in lines), lambda x, y: x != y))
        heads = [(i + 1, len(m.group(1))) for i, t in enumerate(lines)
                 if not fenced[i] and (m := re.match(r"(#{1,6})\s", t))]
        above = [h for h in heads if h[0] <= line]
        found = (above[-1][0], min((n - 1 for n, level in heads if n > above[-1][0] and level <= above[-1][1]),
                                   default=len(lines))) if above else None
    else:
        return None
    return found if found and found[1] - found[0] < UNIT_MAX else None


def helpers(repo, path):
    """Excerpts, keyed like pack's citations, of a Python test file's module-level functions not named test_*."""
    try:
        lines = open(os.path.join(repo, path), errors="replace").read().splitlines()
        tree = ast.parse("\n".join(lines))
    except (OSError, SyntaxError, ValueError):
        return {}
    # a fixture's decorator is part of it
    spans = [(min([n.lineno] + [d.lineno for d in n.decorator_list]), n.end_lineno) for n in tree.body
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("test_")]
    return {(f"{path}:{a}-{b}", None): (path, a, b, lines) for a, b in spans if b - a < UNIT_MAX}


def merged(spans):
    # overlapping or touching (first, last) spans as one
    return functools.reduce(lambda runs, s: runs[:-1] + [(runs[-1][0], max(runs[-1][1], s[1]))]
                            if runs and s[0] <= runs[-1][1] + 1 else runs + [s], sorted(spans), [])


def pack(plan_dir, sids, repo, base, cap=PACK_CAP, function_context=False):
    """The context pack of those stages; ValueError for a stage not in the plan."""
    _, phases = read_plan(plan_dir)
    stages = {sid: s for _, _, found in phases for sid, s in found.items()}
    unknown = [sid for sid in sids if sid not in stages]
    if unknown:
        raise ValueError(f"{', '.join(unknown)}: not a stage of the plan")
    cites = {(x["where"], x["shows"]): None for sid in sids for x in stages[sid]["brief"]["context"]["code_read"]}
    tests = {f["path"] for sid in sids for f in stages[sid]["brief"]["files"]
             if f["action"] == "edit" and f["path"].endswith(".py") and TESTY.search(f["path"])}
    found = {**{c: excerpt(repo, base, *c) for c in cites},
             **{k: e for path in sorted(tests) for k, e in helpers(repo, path).items()}}
    files = {e[0]: e[3] for e in found.values() if e}
    spans = [(path, a, b, lines) for path, lines in files.items()
             for a, b in merged([(e[1], e[2]) for e in found.values() if e and e[0] == path])]
    shown = [(f"### {path}:{a}-{b}\n" + "\n".join(f"{n}: {lines[n - 1]}" for n in range(a, b + 1)),
              [c[0] for c, e in found.items() if e and e[0] == path and a <= e[1] and e[2] <= b])
             for path, a, b, lines in spans]
    paths = sorted({f["path"] for sid in sids for f in stages[sid]["brief"]["files"]}
                   | {WHERE.fullmatch(w.strip().strip("`")).group(1) for w, _ in cites})
    changes = changes_since(repo, base, paths, cap, function_context)
    extra = sibling("pack_sections").sections(plan_dir, repo, base,
                                              [f for sid in sids for f in stages[sid]["brief"]["files"]])
    not_found = bullets([c for c, e in found.items() if e is None], lambda c: f"`{c[0]}` (shows `{c[1]}`)")

    def render(kept, left, definitions):
        return "\n".join(["Context pack:", "", "Not found:"] + not_found + ["", "Helpers:"] + extra["helpers"]
                         + ["", "Definitions:"] + definitions + ["", "Headroom:"] + extra["headroom"]
                         + ["", "Excerpts:"] + ([t for t, _ in kept] or ["none"])
                         + ["", f"Changes since {base}:", changes or "none", "", "Left out (over the cap):"]
                         + bullets([w for _, ws in left for w in ws], lambda w: f"`{w}`")) + "\n"

    def fit(kept, left, definitions):
        # leaves Definitions out, then the largest excerpt, until the pack fits or no excerpt is left
        text = render(kept, left, definitions)
        if len(text) <= cap or (not kept and definitions == OMITTED):
            return text
        if definitions != OMITTED:
            return fit(kept, left, OMITTED)
        largest = max(kept, key=lambda k: len(k[0]))
        return fit([k for k in kept if k is not largest], left + [largest], definitions)

    return fit(shown, [], extra["definitions"])


def changes_since(repo, base, paths, cap, function_context):
    """The diff of the paths from base to the working tree with files not yet added, or the command when over
    the cap; ValueError when git fails."""
    option = ["--function-context"] if function_context else []
    command = ["git", "-C", repo, "diff", *option, base, "--", *paths]
    d = subprocess.run(command, capture_output=True, text=True, errors="replace")
    if d.returncode:
        raise ValueError(f"git diff {base}: {(d.stderr + d.stdout).strip()}")
    # git diff base leaves out files not yet added, such as a stage's new file before its commit
    new = subprocess.run(["git", "-C", repo, "ls-files", "--others", "--exclude-standard", "-z", "--", *paths],
                         capture_output=True, text=True, errors="replace", check=True).stdout.split("\0")
    added = [subprocess.run(["git", "-C", repo, "diff", "--no-index", "--", os.devnull, f],
                            capture_output=True, text=True, errors="replace") for f in new if f]
    failed = [a for a in added if a.returncode > 1]
    if failed:
        raise ValueError(f"git diff {base}: {failed[0].stderr.strip()}")
    diff = d.stdout + "".join(a.stdout for a in added)
    return diff.rstrip("\n") if len(diff) <= cap else \
        "over the cap; run: " + " ".join(["git", "diff", *option, base, "--", *paths])


def sibling(name):
    """The module scripts/NAME.py, loaded on call: measure.py, which pack_sections.py loads, loads this file."""
    spec = importlib.util.spec_from_file_location(name, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                     f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def render_plan(plan_dir):
    """Re-render plan.md and every phase.md from the JSON as it is, without checks; returns the paths written."""
    plan, phases = read_plan(plan_dir)
    return [os.path.join(plan_dir, n) for n in write(plan_dir, plan, phases, [ph["phase"] for ph in plan["phases"]])]


# ---- main

def read_json(path):
    with open(path) as f:
        return json.load(f)


def schema_for(name, outline=False):
    schema = read_json(os.path.join(SKILL, name))
    if not outline:
        return schema
    brief = {**schema["properties"]["brief"], "required": OUTLINE}
    return {**schema, "properties": {**schema["properties"], "brief": brief}}


def plan_format(path):
    """plan.json's format, 1 when it names none; the current one when it is not a JSON object, for load to report."""
    try:
        data = read_json(path)
    except ValueError:
        return FORMAT
    return data.get("format", 1) if isinstance(data, dict) else FORMAT


def load(path, schema, r, file):
    try:
        data = read_json(path)
    except OSError:
        r.add(file, "-", "missing", "not written yet")
        return None
    except ValueError as e:
        r.add(file, "-", "json", f"not valid JSON: {e}")
        return None
    errs = [(w, m) for w, m in validate(data, schema) if not (w.startswith("/record") and m.startswith("unknown field "))]
    for where, msg in errs:
        r.add(file, where or "/", "schema", msg)
    return None if errs else data


def load_phase(plan_dir, ph, outline, stage_schema, r):
    # (phase.json or None, {stage id: stage file}); outline mode reads the stage files only
    pdir, num = os.path.join(plan_dir, ph["dir"]), ph["phase"]
    if not os.path.isdir(pdir):
        r.add(f"{ph['dir']}/phase.json", "-", "missing", f"phase folder {ph['dir']} not written yet")
        return None, {}
    pj = None if outline else load(os.path.join(pdir, "phase.json"), schema_for("phase.schema.json"), r,
                                   f"{ph['dir']}/phase.json")
    names = stage_files(pdir)
    if not names:
        r.add(f"{ph['dir']}/phase.json", "-", "missing", f"no stage files in {ph['dir']}")
    for n in names:
        if not n.startswith(num + "."):
            r.add(f"{ph['dir']}/{n}", n[:-5], "id", f"stage {n[:-5]} is in the folder of phase {num}")
    loaded = {n[:-5]: load(os.path.join(pdir, n), stage_schema, r, f"{ph['dir']}/{n}")
              for n in names if n.startswith(num + ".")}
    return pj, {sid: s for sid, s in loaded.items() if s is not None}


def report(r, rendered, quotes):
    for x in r.items:
        print(json.dumps(x))
    print(json.dumps({"summary": {"errors": len(r.errors()), "warnings": len(r.items) - len(r.errors()),
                                  "rendered": rendered, "quotes_checked": quotes}}))
    return 1 if r.errors() else 0


def main(argv):
    args, opts = [], {"--repo": ".", "--spec": None, "--design": None, "--phase": None, "--packet": None,
            "--pack": None, "--base": None}
    outline, i = False, 0
    while i < len(argv):
        if argv[i] in opts and i + 1 < len(argv):
            opts[argv[i]] = argv[i + 1]
            i += 2
        elif argv[i] == "--outline":
            outline, i = True, i + 1
        else:
            args.append(argv[i])
            i += 1
    if len(args) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    plan_dir, repo, scope = args[0], opts["--repo"], opts["--phase"]
    if opts["--pack"] is not None and opts["--base"] is None:
        print("--pack needs --base COMMIT", file=sys.stderr)
        return 2
    if opts["--pack"] is not None or opts["--packet"] is not None:
        try:
            text = (pack(plan_dir, opts["--pack"].split(","), repo, opts["--base"]) if opts["--pack"] is not None
                    else packet(plan_dir, opts["--packet"]))
        except (OSError, ValueError) as e:
            print(e, file=sys.stderr)
            return 2
        if text is None:
            print(f"--packet {opts['--packet']} is not a stage of the plan", file=sys.stderr)
            return 2
        print(text, end="")
        return 0
    r = Report()
    plan_path = os.path.join(plan_dir, "plan.json")
    if not os.path.exists(plan_path):
        print(f"missing {plan_path}", file=sys.stderr)
        return 2
    fmt = plan_format(plan_path)
    if fmt != FORMAT:
        # an older plan fails on every field that changed; one error says what to do instead
        r.add("plan.json", "/format", "format",
              f'plan format {fmt}, current {FORMAT}: convert it as revising.md "Older plans" says')
        return report(r, [], [])
    plan = load(plan_path, schema_for("plan.schema.json"), r, "plan.json")
    if plan and scope is not None and scope not in [ph["phase"] for ph in plan["phases"]]:
        print(f"--phase {scope} is not a phase of the plan", file=sys.stderr)
        return 2
    named = {k: os.path.join(repo, v) for k, v in (plan or {}).get("docs", {}).items()}
    paths = {k: opts[f"--{k}"] or named.get(k) for k in ("spec", "design")}
    try:
        raw = read_docs(paths)
    except OSError as e:
        print(e, file=sys.stderr)
        return 2
    docs = {k: norm(v) for k, v in raw.items()}
    rendered = []
    if plan:
        stage_schema = schema_for("stage.schema.json", outline)
        phases = [(ph, *load_phase(plan_dir, ph, outline, stage_schema, r)) for ph in plan["phases"]]
        stages = flatten(phases)
        build_path = os.path.join(plan_dir, "build.json")
        suite = read_json(build_path).get("suite", "") if os.path.exists(build_path) else ""
        check_plan(plan, stages, repo, docs, scope, outline, suite, r)
        check_spec_numbers(raw.get("spec", ""), stages, outline, r)
        ids = {x["id"] for x in plan["decisions"]}
        # the limits load with shared so main keeps its statement count; each stage carries them to check_stage
        shared, limits = ({c["provided_by"] for c in registry(stages) if set(c["users"]) - {c["provided_by"]}},
                          sibling("over_limit").plan_limits(repo, plan_dir, r))
        for sid, s in stages.items():
            check_revision(sid, s, r)
            if not outline:
                check_stage(sid, {**s, "limits": limits}, ids, repo, docs, scope, shared, r)
        for ph, pj, _ in phases:
            if pj:
                check_phase(f"{ph['dir']}/phase.json", pj["brief"], ids, r)
        clean = [ph["phase"] for ph, pj, _ in phases if pj and not r.errors(ph["dir"] + "/")]
        if clean and not r.errors("plan.json"):
            rendered = write(plan_dir, plan, phases, clean)
    return report(r, rendered, sorted(docs))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
