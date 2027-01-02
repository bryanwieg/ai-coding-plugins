"""Each agent's guide and shared-guidance files, in prompt order."""

import os

from pd.data.plan import SKILLS

_SKILLS = os.path.normpath(SKILLS)
_PLANNING = os.path.join(_SKILLS, "plan-in-phases")
_BUILDING = os.path.join(_SKILLS, "implement-in-phases")
_CURATING = os.path.join(_SKILLS, "curate-repository")
_TEST_CURATING = os.path.join(_SKILLS, "curate-tests")
_SHARED = os.path.join(os.path.dirname(_SKILLS), "shared-guidance")
_PLAN_FORMAT = os.path.join(_SHARED, "plan-format.md")
_OUTLINE_FORMAT = os.path.join(_SHARED, "outline-format.md")
_READING = os.path.join(_SHARED, "reading.md")
_READ_LIMIT = os.path.join(_SHARED, "read-limit.md")
_KEEP_REASONS = os.path.join(_SHARED, "keep-reasons.md")
_REVIEW_PRACTICE = os.path.join(_SHARED, "review-practice.md")
_REVISE_ANSWERS = os.path.join(_SHARED, "revise-answers.md")
_TEXT_RULES = os.path.join(_SHARED, "text-rules.md")
_VALUE_RULES = os.path.join(_SHARED, "value-rules.md")
_STAGE_BUILDER = os.path.join(_BUILDING, "stage-builder.md")
_REVISE_GUIDE = os.path.join(_BUILDING, "revise-guide.md")

AGENTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "plan": (os.path.join(_PLANNING, "layer-plan.md"), (_PLAN_FORMAT, _REVISE_ANSWERS, _READING, _READ_LIMIT)),
    "architecture": (os.path.join(_PLANNING, "architecture-reviewer.md"), (_PLAN_FORMAT, _REVISE_ANSWERS, _READING)),
    "outline": (os.path.join(_PLANNING, "layer-outline.md"),
                (_OUTLINE_FORMAT, _KEEP_REASONS, _REVISE_ANSWERS, _READING, _READ_LIMIT)),
    "outline-review": (os.path.join(_PLANNING, "outline-reviewer.md"),
                       (_OUTLINE_FORMAT, _KEEP_REASONS, _REVISE_ANSWERS, _READING)),
    "brief": (os.path.join(_PLANNING, "layer-brief.md"), (_KEEP_REASONS, _READING, _READ_LIMIT)),
    "brief-review": (os.path.join(_PLANNING, "brief-reviewer.md"), (_READING,)),
    "spec-review": (os.path.join(_PLANNING, "spec-reviewer.md"), (_READING,)),
    "build": (_STAGE_BUILDER, (_TEXT_RULES, _READING)),
    "fix": (_STAGE_BUILDER, (_TEXT_RULES, _READING)),
    "stage-review": (os.path.join(_BUILDING, "stage-reviewer.md"), (_READING,)),
    "stage-repair": (_STAGE_BUILDER, (_TEXT_RULES, _READING)),
    "prepare": (_REVISE_GUIDE, (_READING,)),
    "revise": (_REVISE_GUIDE, (_READING,)),
    "conformance": (os.path.join(_BUILDING, "phase-reviewer.md"), (_REVIEW_PRACTICE, _READING)),
    "structure": (os.path.join(_BUILDING, "code-audit.md"), (_REVIEW_PRACTICE, _READING)),
    "test-writer": (os.path.join(_BUILDING, "test-writer.md"), (_VALUE_RULES, _READING)),
    "suite-speeder": (os.path.join(_BUILDING, "suite-speeder.md"), (_READING,)),
    "test-reviewer": (os.path.join(_BUILDING, "test-reviewer.md"), (_VALUE_RULES, _READING)),
    "curator": (os.path.join(_CURATING, "curator.md"), (_TEXT_RULES, _READING)),
    "curator-check": (os.path.join(_CURATING, "curator-check.md"), (_READING,)),
    "test-curator": (os.path.join(_TEST_CURATING, "test-curator.md"), (_VALUE_RULES, _READING)),
}
