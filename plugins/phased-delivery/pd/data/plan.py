import functools
import itertools
import json
import os
import re
from dataclasses import dataclass, field

from . import files

SKILLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "skills")
SCHEMAS = {"plan": "plan-in-phases/plan.schema.json", "phase": "plan-in-phases/phase.schema.json",
           "stage": "plan-in-phases/stage.schema.json", "review": "implement-in-phases/review.schema.json",
           "mode": "plan-in-phases/mode.schema.json", "planner": "plan-in-phases/planner.schema.json",
           "report": "implement-in-phases/report.schema.json"}
OUTLINE = ["revision", "title", "order", "files", "provides", "uses"]
LAYERS = ("plan", "outline", "brief", "architecture", "outline-review", "spec-review",
          "brief-review")  # the planning calls' outputs
# each planning layer's answers part, beside its draft part in one schema for every step of a session
ANSWERS = {"plan": "reader_answers", "outline": "answers", "brief": "item_answers"}
# the stored draft's fields the driver writes: a brief's files and answers come from the outline
OWNED = {"plan": (ANSWERS["plan"],), "brief": ("files", "answers", ANSWERS["brief"])}
# the optional parts only a revise after a review (draft) or a reviewer check (review) fills
OPTIONAL = {"draft": "finding_answers", "review": "verdicts"}
REPORT_KINDS = ("build", "fix", "prepare", "revise", "conformance", "structure", "test-writer", "test-reviewer",
                "curator", "curator-check", "test-curator", "stage-review", "stage-repair", "suite-speeder")
OUTLINE_BRIEF = OUTLINE + ["kind", "load", "answers", "tests"]
STAGE_FILE = re.compile(r"\d\d\.\d+\.json")
TEST = re.compile(r"(^|/)tests?/|(^|/)test_[^/]*$|_test\.\w+$|\.test\.\w+$|(^|/)conftest\.py$")


@dataclass(frozen=True)
class PhaseFiles:
    dir: str
    phase: dict


@dataclass(frozen=True)
class Plan:
    dir: str
    plan: dict
    phases: list[PhaseFiles]

    def stage_path(self, sid: str) -> str:
        """The stage file of stage sid, such as 01.2; ValueError naming an unknown phase."""
        return os.path.join(self.phase_dir(sid.split(".")[0]), f"{sid}.json")

    def phase_dir(self, phase: str) -> str:
        """The folder of phase, such as 01; ValueError naming an unknown phase."""
        dirs = {entry["phase"]: ph.dir for entry, ph in zip(self.plan["phases"], self.phases)}
        if phase not in dirs:
            raise ValueError(f"{os.path.join(self.dir, 'plan.json')}: no phase {phase!r}")
        return dirs[phase]


@dataclass(frozen=True)
class RecordedPhase:
    """One phase of plan.json with its records as they are, unchecked; reviews keyed by (pass, round), and
    shelved, the review files a review restart put aside, by (pass, round, the restart's number); repaired, (stage id,
    finding) of each stage review finding an accepted repair fixed."""

    id: str
    name: str
    dir: str
    rec: dict
    notes: list[str]
    stages: dict[str, dict]
    reviews: dict[tuple, dict]
    shelved: dict[tuple, dict] = field(default_factory=dict)
    repaired: list[tuple[str, dict]] = field(default_factory=list)


def is_test(path: str) -> bool:
    return TEST.search(path) is not None


def read_plan(dir: str) -> Plan:
    """The plan in dir, every file validated; ValueError naming the file and field."""
    plan = _read_valid(os.path.join(dir, "plan.json"), "plan")
    phases = [PhaseFiles(os.path.join(dir, ph["dir"]), _read_valid(os.path.join(dir, ph["dir"], "phase.json"), "phase"))
              for ph in plan["phases"]]
    return Plan(dir, plan, phases)


def read_plan_files(plan_dir: str) -> tuple[dict, list[tuple[dict, dict, dict]]]:
    """(plan.json, [(its phase entry, phase.json, {stage id: stage file})]) as they are, unchecked."""
    plan = files.load_json(os.path.join(plan_dir, "plan.json"))
    return plan, [(ph, *_phase_files(os.path.join(plan_dir, ph["dir"]))) for ph in plan["phases"]]


def planned_names(plan_dir: str) -> set[str]:
    plan, phases = read_plan_files(plan_dir)
    flat = itertools.chain.from_iterable
    briefs = [s["brief"] for s in flat(stages.values() for _, _, stages in phases)]
    contracts = [*plan.get("existing", []), *flat(ph.get("provides", []) for ph, _, _ in phases),
                 *flat(b.get("provides", []) for b in briefs)]
    return {c["name"] for c in contracts} | set(flat(b.get("uses", []) for b in briefs))


def stage_names(pdir: str) -> list[str]:
    """The stage file names in the phase folder pdir, in stage number order."""
    return sorted(filter(STAGE_FILE.fullmatch, os.listdir(pdir)), key=lambda n: [int(x) for x in n[:-5].split(".")])


def _phase_files(pdir):
    return files.load_json(os.path.join(pdir, "phase.json")), {n[:-5]: files.load_json(os.path.join(pdir, n))
                                                               for n in stage_names(pdir)}


def read_stage(path: str) -> dict:
    """The stage file at path, validated; ValueError naming the file and field."""
    return _read_valid(path, "stage")


# unchecked: a stage dict reaches pd through read_stage, already validated
write_stage = files.save_json


def read_review(path: str) -> dict:
    """A review or pass file at path, validated; ValueError naming the file and field."""
    return _read_valid(path, "review")


@functools.cache
def schema(name: str) -> dict:
    loaded = files.load_json(os.path.join(SKILLS, SCHEMAS[name]))
    # a stage's open findings refer to the review's finding, and a $ref resolves only within its own root
    return {**loaded, "definitions": {"finding": _review_finding()}} if name == "stage" else loaded


def _review_finding():
    return schema("review")["properties"]["findings"]["items"]


def outline_schema() -> dict:
    stage = schema("stage")
    brief = {**stage["properties"]["brief"], "required": OUTLINE}
    return {**stage, "properties": {**stage["properties"], "brief": brief}}


def is_outline(brief: dict) -> bool:
    """True when brief is an outline's, which has no goal yet."""
    return "goal" not in brief


def layer_schema(layer: str) -> dict:
    """The --json-schema object of a planning call's output for layer; ValueError naming any other layer."""
    if layer not in LAYERS:
        raise ValueError(f"no layer {layer!r}: one of {', '.join(LAYERS)}")
    # the embedded schemas' $refs resolve against the root, so their definitions move there
    defs = schema("plan")["definitions"] | schema("phase")["definitions"] | schema("planner")["definitions"]
    root = {"type": "object", "additionalProperties": False, "definitions": defs}
    if layer == "spec-review":
        return {**root, "required": ["spec_verdicts"], "properties": _ref("spec_verdicts")}
    if layer == "brief-review":
        answered = _ref("brief_findings") | _ref("open_item_answers")
        return {**root, "required": list(answered), "properties": answered}
    if layer in ("architecture", "outline-review"):
        findings = {"$ref": "#/definitions/findings"} if layer == "architecture" else _outline_findings()
        return {**root, "required": ["findings"], "properties": {"findings": findings, **_ref(OPTIONAL["review"])}}
    # the API refuses a top-level anyOf, so "the answer or questions" is checked by planner_call's verdict
    request = {"files_request": {"$ref": "#/definitions/files_request"}} if layer in ("outline", "brief") else {}
    revise = _ref(OPTIONAL["draft"]) if layer in ("plan", "outline") else {}
    return {**root, "properties": {**_answers()[layer], **request, **revise,
                                   "questions": {"$ref": "#/definitions/questions"}}}


def _outline_findings():
    """An outline reviewer may also mark a finding plan; the architecture review's now findings already go there."""
    findings = schema("planner")["definitions"]["findings"]
    item = findings["items"]
    when = {"enum": [*item["properties"]["when"]["enum"], "plan"]}
    return {**findings, "items": {**item, "properties": {**item["properties"], "when": when}}}


def _ref(name):
    return {name: {"$ref": f"#/definitions/{name}"}}


def call_schema(kind: str) -> dict:
    """The --json-schema object of a driver call's report for kind; ValueError naming any other kind."""
    if kind not in REPORT_KINDS:
        raise ValueError(f"no report kind {kind!r}: one of {', '.join(REPORT_KINDS)}")
    report = schema("report")
    # the kinds' $refs resolve against the root, so the shared definitions move there with the review's finding
    return {**report["kinds"][kind], "definitions": report["definitions"] | {"finding": _report_finding()}}


def _report_finding():
    """Structured output requires every field, using null for optional finding fields."""
    finding = _review_finding()
    fields = {k: v for k, v in finding["properties"].items() if k not in ("by", "waived", "carried_id")}
    nullable = {k: {"enum": [*fields[k]["enum"], None]} for k in fields if k not in finding["required"]}
    return {**finding, "required": list(fields), "properties": fields | nullable}


def _answers():
    """Each planning layer's output fields other than questions: its draft part and its answers part, each
    optional, as planner_call checks which part a step must fill."""
    stage = schema("stage")["properties"]["brief"]
    plan = {k: v for k, v in schema("plan").items() if k != "definitions"}
    item = {"type": "object", "additionalProperties": False, "required": ["id", "brief"],
            "properties": {"id": {"type": "string", "pattern": r"^\d\d\.\d+$"}, "brief": _outline_brief(stage)}}
    answer = stage["properties"]["answers"]["items"]
    staged = {**answer, "required": ["stage", *answer["required"]],
              "properties": {"stage": item["properties"]["id"], **answer["properties"]}}
    return {"plan": {"plan": _unrequired(plan, OWNED["plan"]),
                     ANSWERS["plan"]: plan["properties"][ANSWERS["plan"]]},
            "brief": {"brief": _unrequired(stage, OWNED["brief"]),
                      ANSWERS["brief"]: _item_verdicts(stage["properties"][ANSWERS["brief"]])},
            "outline": {"phase": schema("phase")["properties"]["brief"],
                        "stages": {"type": "array", "minItems": 1, "items": item},
                        ANSWERS["outline"]: {"type": "array", "items": staged}}}


def _item_verdicts(answers):
    """The brief call's item_answers less `pattern found`, a verdict stored files keep but a new brief never gives."""
    item = answers["items"]
    verdict = {"enum": [v for v in item["properties"]["verdict"]["enum"] if v != "pattern found"]}
    return {**answers, "items": {**item, "properties": {**item["properties"], "verdict": verdict}}}


def _unrequired(doc, keys):
    """A schema that takes keys but asks for none: an answer copied from the stored file holds them."""
    return {**doc, "required": [k for k in doc["required"] if k not in keys]}


def without_owned(layer: str, out: dict) -> dict:
    """A planning call's output with the OWNED fields taken out of its draft."""
    if layer not in OWNED or not isinstance(out.get(layer), dict):
        return out
    return {**out, layer: {k: v for k, v in out[layer].items() if k not in OWNED[layer]}}


def _outline_brief(stage):
    tests = stage["properties"]["tests"]
    outcome = {**tests["items"], "properties": {**tests["items"]["properties"], "kind": {"enum": ["outcome"]}}}
    props = {k: stage["properties"][k] for k in OUTLINE_BRIEF}
    return {**stage, "required": OUTLINE_BRIEF, "properties": {**props, "tests": {**tests, "items": outcome}}}


def load_checked(path: str, schema: dict, file: str) -> tuple[dict | None, list[dict]]:
    """(the file's data or None, its missing, json or schema problems)."""
    try:
        with open(path) as f:
            data = json.load(f)
    except OSError:
        return None, [_problem(file, "-", "missing", "not written yet")]
    except ValueError as e:
        return None, [_problem(file, "-", "json", f"not valid JSON: {e}")]
    errs = _schema_errors(data, schema)
    return (None if errs else data), [_problem(file, where or "/", "schema", msg) for where, msg in errs]


def _problem(file, where, kind, msg):
    return {"file": file, "where": where, "kind": kind, "msg": msg, "level": "error"}


def _schema_errors(data, schema):
    # Allow retired record fields for compatibility with older builds.
    return [(where, msg) for where, msg in files.validate(data, schema)
            if not (where.startswith("/record") and not where.startswith("/record/speed_ups/")
                    and msg.startswith("unknown field "))]


def _read_valid(path, name):
    data = files.load_json(path)
    problems = _schema_errors(data, schema(name))
    if problems:
        raise ValueError(f"{path}: " + "; ".join(f"{where or '/'} {msg}" for where, msg in problems))
    return data
