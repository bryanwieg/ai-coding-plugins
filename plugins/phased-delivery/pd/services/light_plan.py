import os
import re
import shlex
import shutil
from typing import NamedTuple

from pd.data.files import load_json, save_json
from pd.data.plan import is_test
from pd.data.settings import load_settings
from pd.effects.system import Git, Runner
from pd.rules.small_brief import driver_brief
from pd.services.load import dimensions
from pd.services.mode import schema_problems
from pd.services.plan_check import LAYERED, check, listed_items

PHASE_DIR = "01-light"
NO_LOAD = {"pattern": None, "choices": [], "relies_on": [], "semantics": [], "after_run": False, "retires": []}
KEEP = {"verdict": "keep", "reason": "atomic change", "command": "", "file": ""}
COVERS = {"verdict": "covers", "reason": "the test's behaviour is the approved one", "command": "", "file": ""}
# the items the driver brief cannot answer, each with the answer a light plan gives
FIXED_ANSWERS = {"candidate": KEEP, "proves": COVERS}
UNLISTED_KEY = re.compile(r"(?:missing|unknown field) '(.+)'")
# the form field that fills each generated brief field, which plan-check names in its problems
FORM_FIELDS = {"title": "/change", "goal": "/change", "role": "/change", "after": "/done_when"}


class _Folder(NamedTuple):
    path: str
    repo: str
    build: dict
    rules: list[dict]


def write_light_plan(form: dict, plan_dir: str, repo: str) -> tuple[list[dict], str | None]:
    """(the problems by form field or build.json, None), or ([], the phase folder) of the plan written.
    ValueError for a folder that holds a plan, lacks a file or has invalid settings; OSError for I/O."""
    folder = _opened(plan_dir, repo)
    problems = _form_problems(form)
    if problems:
        return problems, None
    stage = _stage(form, folder)
    if stage is None:
        return [{"where": "build.json", "kind": "checks", "msg": "a file matches a check rule; set test_command",
                 "level": "error"}], None
    problems = _written(folder, form, stage)
    return problems, None if problems else os.path.join(plan_dir, PHASE_DIR)


def _opened(plan_dir, repo):
    plan_path = os.path.join(plan_dir, "plan.json")
    if os.path.exists(plan_path):
        raise ValueError(f"{plan_path}: already exists; write the light plan in a new plan folder")
    build = load_json(os.path.join(plan_dir, "build.json"))
    # without it the brief's items would be listed only later, unanswered
    load_json(os.path.join(plan_dir, "models-available.json"))
    return _Folder(plan_dir, repo, build, load_settings(repo, plan_dir)["check_rules"])


def _form_problems(form):
    found = schema_problems(form, "light")
    if found:
        return [{**p, "where": _schema_field(p)} for p in found]
    if not _title(form).strip():
        return [{"where": "/change", "kind": "schema", "msg": "the first line is empty; it is the commit subject",
                 "level": "error"}]
    wrong = _wrong_test_name(form)
    return [{"where": "/test_name", "kind": "schema", "msg": wrong, "level": "error"}] if wrong else []


def _test_only(form):
    return bool(form.get("test")) and all(is_test(f["path"]) for f in form["files"])


def _wrong_test_name(form):
    name = form.get("test_name")
    if not _test_only(form):
        return "allowed only when test is set and every file is a test file" if name is not None else None
    if name is None:
        return "required when test is set and every file is a test file"
    if name.partition("::")[0] not in [f["path"] for f in form["files"]]:
        return "its path is none of the form's files"
    return None


def _schema_field(found):
    key = UNLISTED_KEY.fullmatch(found["msg"])
    return f"{found['where']}/{key[1]}" if key else found["where"]


def _title(form):
    return form["change"].splitlines()[0]


def _stage(form, folder):
    """None when a check rule matches and build.json has no test_command."""
    tests = [{"test": form["test_name"], "kind": "outcome", "action": "writes", "proves": form["test"],
              "outcome": "O1"}] if _test_only(form) else []
    outline = {"revision": 1, "title": _title(form), "kind": "tests" if tests else "internals", "order": "first",
               "files": form["files"], "provides": [], "uses": [], "tests": tests, "load": NO_LOAD}
    dims = dimensions(outline, Git(folder.repo, Runner()), "HEAD")
    items = listed_items(folder.path, outline, dims, folder.rules)
    answerable = [i for i in items if i["kind"] not in FIXED_ANSWERS]
    command = folder.build.get("test_command")
    brief = driver_brief(outline, answerable, folder.rules, command)
    if brief is None:
        return None
    fixed = [{"id": i["id"], **FIXED_ANSWERS[i["kind"]]} for i in items if i["kind"] in FIXED_ANSWERS]
    own_checks = [f"{command} {shlex.quote(t['test'])}" for t in tests if command]
    return {"brief": {**brief, "goal": form["change"], "done_when": form["done_when"],
                      "checks": brief["checks"] + own_checks, "item_answers": brief["item_answers"] + fixed},
            "record": {"items": items, "brief_by": "driver"}}


def _plan(form):
    files = [{k: f[k] for k in ("path", "action", "lines")} for f in form["files"]]
    outcome = {"id": "O1", "title": _title(form), "observable": form.get("test") or "; ".join(form["done_when"]),
               "how_to_check": "run the approved test" if form.get("test") else "read the change against it",
               "sources": [{"doc": "spec", "section": "light form, change", "quote": form["change"]}], "phase": "01"}
    return {"format": LAYERED, "description": _title(form), "goal": form["change"], "why": "The user asked for it.",
            "size": {"verdict": "light", "evidence": ["one stage, written from the light form"]},
            "outcomes": [outcome], "decisions": [], "existing": [],
            "phases": [{"phase": "01", "dir": PHASE_DIR, "name": "light", "kind": "work", "depends_on": [],
                        "provides": [], "files": files}]}


def _phase(form, test_limit):
    brief = {"role": form["change"], "why": "The user asked for it.", "how": "One stage makes the whole change.",
             "before": "The repository does not hold the change.", "after": "; ".join(form["done_when"]),
             "assumptions": [], "test_budget": f"New test cases allowed: {test_limit}.", "notes": []}
    return {"brief": brief, "record": {}}


def _written(folder, form, stage):
    """The problems that refuse the plan, of which nothing is left then."""
    generated = [n for n in ("plan.json", "plan.md") if not os.path.exists(os.path.join(folder.path, n))]
    os.mkdir(os.path.join(folder.path, PHASE_DIR))
    try:
        problems = _saved(folder, form, stage)
    except BaseException:
        _discard(folder.path, generated)
        raise
    if problems:
        _discard(folder.path, generated)
    return problems


def _saved(folder, form, stage):
    test_limit = 1 if form.get("test") else 0
    docs = {"plan.json": _plan(form), f"{PHASE_DIR}/phase.json": _phase(form, test_limit),
            f"{PHASE_DIR}/01.1.json": stage}
    for name, data in docs.items():
        save_json(os.path.join(folder.path, name), data)
    found = check(folder.path, folder.repo, {"spec": None, "design": None}, False, None).problems
    problems = _by_field([x for x in found if x["level"] == "error"], form)
    if not problems:
        save_json(os.path.join(folder.path, "build.json"), {**folder.build, "test_limit": test_limit})
    return problems


def _discard(plan_dir, generated):
    shutil.rmtree(os.path.join(plan_dir, PHASE_DIR))
    for path in [os.path.join(plan_dir, n) for n in generated]:
        if os.path.exists(path):
            os.remove(path)


def _by_field(errors, form):
    """One problem for each field and message: several generated files hold the same form field."""
    named = [{"where": _form_field(x, form), **{k: x[k] for k in ("kind", "msg", "level")}} for x in errors]
    return list({(p["where"], p["msg"]): p for p in named}.values())


def _form_field(found, form):
    field = found["where"].partition("/")[2]
    head = field.split("/")[0]
    if head in FORM_FIELDS:
        return FORM_FIELDS[head]
    if head in form:
        return f"/{field}"
    if found["kind"] in ("checks", "checks-none"):  # the stage's checks come from build.json's test_command
        return "build.json"
    named = [i for i, f in enumerate(form["files"]) if f["path"] in found["msg"]]
    # a path may be part of another: the longest one named is the file meant
    return f"/files/{max(named, key=lambda i: len(form['files'][i]['path']))}" if named else "/files"
