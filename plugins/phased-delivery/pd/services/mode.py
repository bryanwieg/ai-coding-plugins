"""The repository search of the planning-mode estimate: the files that mention a term and the reach of each part."""

import os

from pd.data.files import load_json, validate
from pd.data.plan import schema, stage_names
from pd.effects.system import Git, Runner
from pd.rules.mode import MAX_FILES_PER_TERM, QUICK_PHASES, QUICK_STAGES, REACHES, UNSURE, plan_parts, score

MAX_OPENED = 5
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".plan"}
MAX_BYTES = 1_000_000
PHASE_MARK = "Implement with the implement-in-phases skill"
DOC_NAMES = {"README", "CHANGELOG", "CONTRIBUTING", "HISTORY", "NEWS"}
DOC_DIRS = {"docs", "doc"}


def schema_problems(data: dict, part: str) -> list[dict]:
    """The problems of data against mode.schema.json's definition part (terms or form)."""
    rooted = {"$ref": f"#/definitions/{part}", "definitions": schema("mode")["definitions"]}
    return [_problem(w, "schema", m) for w, m in validate(data, rooted)]


def _problem(where, kind, msg, level="error"):
    return {"where": where, "kind": kind, "msg": msg, "level": level}


# ---- searching (the agent never searches during the estimate; these do)

def _walked(repo):
    files = []
    for root, dirs, names in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        files += [os.path.relpath(os.path.join(root, n), repo) for n in names]
    return sorted(files)


def repo_files(repo: str) -> list[str]:
    """The repository's tracked and unignored files; every file outside the skipped folders when git cannot list them."""
    try:
        listed = Git(repo, Runner()).listed()
    except OSError:
        return _walked(repo)
    if listed is None:
        return _walked(repo)
    return sorted(f for f in listed if not set(f.split("/")) & SKIP_DIRS)


def _read_text(path):
    """The file's text; None when it is too big, unreadable or binary."""
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return None
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    return None if b"\0" in data else data.decode("utf-8", "replace")


def texts(repo: str, skip: str | None = None) -> list[tuple[str, str]]:
    """Text files of the repository, except the input file and plan folders (phase files and
    their model tables mention every name and are not users of it)."""
    paths = [f for f in repo_files(repo) if not (skip and os.path.abspath(os.path.join(repo, f)) == skip)]
    read = [(f, _read_text(os.path.join(repo, f))) for f in paths]
    out = [(f, t) for f, t in read if t is not None]
    marked = [f for f, t in out if t.startswith("# Phase ") and PHASE_MARK in t[:500]]
    # new layout <plan>/NN-name/phase.md: drop all of <plan>/
    trees = {os.path.dirname(os.path.dirname(f)) + "/" for f in marked if os.path.basename(f) == "phase.md"}
    dirs = {os.path.dirname(f) for f in marked if os.path.basename(f) != "phase.md"}
    return [(f, t) for f, t in out if os.path.dirname(f) not in dirs and not f.startswith(tuple(trees))]


def is_doc(path: str) -> bool:
    """Documentation describes names; it does not use them, so it is never reach."""
    *dirs, name = path.split("/")
    return name.split(".")[0].upper() in DOC_NAMES or bool(set(dirs) & DOC_DIRS)


def mentions(corpus: list[tuple[str, str]], needle: str, ignore_case: bool) -> list[str]:
    n = needle.lower() if ignore_case else needle
    return [f for f, t in corpus if n in (t.lower() if ignore_case else t)]


def _code_texts(repo, skip=None):
    return [(f, t) for f, t in texts(repo, skip) if not is_doc(f)]


def _users(corpus, part):
    """The files that use the part's changed names, its own files left out."""
    own = {f["path"] for f in part["files"]}
    return set().union(*(mentions(corpus, n, False) for n in part["changes"])) - own


def _reached(part, users):
    docs_only = bool(part["files"]) and all(is_doc(f["path"]) for f in part["files"])
    return {**part, "reach": sorted(users), "reach_files": len(users), "docs_only": docs_only}


# ---- the two calls

def _located(corpus, term):
    named = {f for f, _ in corpus if term.lower() in f.lower()}
    found = sorted(set(mentions(corpus, term, True)) | named)
    return {"term": term, "files": found[:MAX_FILES_PER_TERM], "more": max(0, len(found) - MAX_FILES_PER_TERM)}


def locate(terms: dict, repo: str, skip: str | None = None) -> list:
    """One {term, files, more} per term: the repository files that mention it."""
    corpus = texts(repo, skip)
    return [_located(corpus, t) for t in terms["terms"]]


def _opened_problems(opened, repo, sketch):
    out = []
    if sketch and opened:
        out.append(_problem("/opened", "limit", "a sketch is written before opening any file"))
    if len(opened) > MAX_OPENED:
        out.append(_problem("/opened", "limit", f"{len(opened)} files opened; the estimate reads at most {MAX_OPENED}"))
    missing = [f for f in opened if not os.path.isfile(os.path.join(repo, f))]
    return out + [_problem("/opened", "files", f"{f} does not exist") for f in missing]


def _file_problems(part, known):
    out = []
    for f in part["files"]:
        exists = f["path"] in known
        if f["action"] == "create" and exists:
            out.append(("files", f"{f['path']} exists; use edit"))
        elif f["action"] != "create" and not exists:
            out.append(("files", f"{f['path']} does not exist"))
    return out


def _change_problems(part):
    kind, changes = part["kind"], part["changes"]
    out = []
    if kind in REACHES and not changes:
        out.append(("changes", f"a {kind} part names what others see change (a key, signature, route, format)"))
    out += [("changes", f"{n!r} is too short to search for; give the whole name", "warning")
            for n in changes if len(n) < 4]
    if kind not in REACHES and changes:
        out.append(("changes", f"changes are not counted for kind {kind}", "warning"))
    return out


def _part_problems(part, sketch, known):
    """(kind, msg[, level]) of each problem of one part; known holds the paths that exist or an earlier part creates."""
    out = []
    if not sketch and not part["files"]:
        out.append(("files", "every part lists its files once they are located"))
    if not sketch and part["lines"] == UNSURE:
        out.append(("lines", "pick a bucket; unsure is for the sketch only"))
    out += _file_problems(part, known) + _change_problems(part)
    if part["kind"] == "data" and "existing_data" not in part:
        out.append(("schema", "a data part says whether data already exists (existing_data)"))
    if part["kind"] == "new" and any(f["action"] != "create" for f in part["files"]):
        out.append(("kind", "a new part edits existing files; if existing code calls it, the edit is its own part",
                    "warning"))
    return out


def check_form(form: dict, repo: str, sketch: bool = False) -> list[dict]:
    """The problems of a form or sketch beyond its schema."""
    out = _opened_problems(form["opened"], repo, sketch)
    created = frozenset()
    for i, p in enumerate(form["parts"]):
        on_disk = {f["path"] for f in p["files"] if os.path.exists(os.path.join(repo, f["path"]))}
        out += [_problem(f"/parts/{i}", *t) for t in _part_problems(p, sketch, created | on_disk)]
        created = created | {f["path"] for f in p["files"] if f["action"] == "create"}
    return out


def with_reach(form: dict, repo: str, skip: str | None = None) -> list[dict]:
    """The form's parts, each with the users of its changed names outside its files."""
    reaching = [p["kind"] in REACHES and bool(p["changes"]) for p in form["parts"]]
    corpus = _code_texts(repo, skip) if any(reaching) else []
    return [_reached(p, _users(corpus, p) if r else set()) for p, r in zip(form["parts"], reaching)]


def _stages(pdir):
    return {n[:-5]: load_json(os.path.join(pdir, n)) for n in stage_names(pdir)}


def rescore(plan_dir: str, repo: str) -> dict:
    """The summary of the score of a written plan: one part per stage."""
    plan = load_json(os.path.join(plan_dir, "plan.json"))
    dirs = [os.path.join(plan_dir, ph["dir"]) for ph in plan["phases"] if ph["kind"] != "docs"]
    phases = [_stages(d) for d in dirs]
    corpus = _code_texts(repo)
    plan_abs = os.path.abspath(plan_dir) + os.sep
    in_plan = {f for f, _ in corpus if os.path.abspath(os.path.join(repo, f)).startswith(plan_abs)}
    parts = [_reached(p, (_users(corpus, p) - in_plan) | p["listed"]) for p in plan_parts(plan, phases)]
    mode, total, rows, reasons = score(parts, [], [])
    stages = max((len(ph) for ph in phases), default=0)
    if len(phases) > QUICK_PHASES or stages > QUICK_STAGES:
        reasons.append(f"{len(phases)} phases, up to {stages} stages: more than {QUICK_PHASES} phase of "
                       f"{QUICK_STAGES} stages -> full")
        mode = "full"
    shown = [{**r, "kind": p["kind"], "reach_files": p["reach"][:MAX_FILES_PER_TERM]} for r, p in zip(rows, parts)]
    return {"mode": mode, "total": total, "parts": shown, "reasons": reasons}
