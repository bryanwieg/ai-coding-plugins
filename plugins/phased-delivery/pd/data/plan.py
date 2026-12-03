"""A plan folder: plan.json, its phase folders with phase.json and stage files, and review files."""

import functools
import os
import re
from dataclasses import dataclass

from . import files

SKILLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "skills")
SCHEMAS = {"plan": "plan-in-phases/plan.schema.json", "phase": "plan-in-phases/phase.schema.json",
           "stage": "plan-in-phases/stage.schema.json", "review": "implement-in-phases/review.schema.json"}
TEST = re.compile(r"(^|/)tests?/|(^|/)test_[^/]*$|_test\.\w+$|\.test\.\w+$|(^|/)conftest\.py$")


@dataclass(frozen=True)
class PhaseFiles:
    """One phase folder and its phase.json."""

    dir: str
    phase: dict


@dataclass(frozen=True)
class Plan:
    """A plan folder, its plan.json and its phases in order."""

    dir: str
    plan: dict
    phases: list[PhaseFiles]

    def stage_path(self, sid: str) -> str:
        """The stage file of stage sid, such as 01.2."""
        raise NotImplementedError

    def phase_dir(self, phase: str) -> str:
        """The folder of phase, such as 01."""
        raise NotImplementedError


def is_test(path: str) -> bool:
    """True when path is a test file or lies in a test folder."""
    return TEST.search(path) is not None


def read_plan(dir: str) -> Plan:
    """The plan in dir, every file validated; ValueError naming the file and field."""
    plan = _read_valid(os.path.join(dir, "plan.json"), "plan")
    phases = [PhaseFiles(os.path.join(dir, ph["dir"]), _read_valid(os.path.join(dir, ph["dir"], "phase.json"), "phase"))
              for ph in plan["phases"]]
    return Plan(dir, plan, phases)


def read_stage(path: str) -> dict:
    """The stage file at path, validated; ValueError naming the file and field."""
    return _read_valid(path, "stage")


def write_stage(path: str, stage: dict) -> None:
    """Save the stage file at path, validated first; ValueError naming the file and field."""
    files.save_json(path, _checked(path, stage, "stage"))


def read_review(path: str) -> dict:
    """A review or pass file at path, validated; ValueError naming the file and field."""
    return _read_valid(path, "review")


@functools.cache
def _schema(name):
    return files.load_json(os.path.join(SKILLS, SCHEMAS[name]))


def _read_valid(path, name):
    return _checked(path, files.load_json(path), name)


def _checked(path, data, name):
    # records written by older builds keep fields the schema has since dropped; plan-check accepts them too
    problems = [(where, msg) for where, msg in files.validate(data, _schema(name))
                if not (where.startswith("/record") and msg.startswith("unknown field "))]
    if problems:
        raise ValueError(f"{path}: " + "; ".join(f"{where or '/'} {msg}" for where, msg in problems))
    return data
