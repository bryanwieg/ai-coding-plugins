"""A plan folder: plan.json, its phase folders with phase.json and stage files, and review files."""

from dataclasses import dataclass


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


def read_plan(dir: str) -> Plan:
    """The plan in dir, every file validated; ValueError naming the file and field."""
    return Plan(dir, {}, [])


def read_stage(path: str) -> dict:
    """The stage file at path, validated; ValueError naming the file and field."""
    return {}


def write_stage(path: str, stage: dict) -> None:
    """Save the stage file at path."""


def read_review(path: str) -> dict:
    """A review or pass file at path, validated; ValueError naming the file and field."""
    return {}
