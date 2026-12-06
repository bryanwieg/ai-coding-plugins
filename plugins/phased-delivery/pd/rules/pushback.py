"""Scripted pushback on a stage's routing: the load facts behind each need, the routing candidates that hold, and the
errors of a layered plan (format 3) that leaves one of them unanswered."""


def load_facts(brief: dict, dims: dict) -> list[dict]:
    """Each fact behind a need above 0: {need, key, text, declared}, declared when the brief's load states it."""
    return []


def candidates(brief: dict, dims: dict, one_fact: list[str]) -> list[str]:
    """The candidate types that hold, of one-fact, band-edge, unconnected, no-pattern-crossing and internals-modules;
    one_fact names the facts whose drop alone lowers the stage's tier."""
    return []


def answer_problems(sid: str, s: dict, facts: list[dict], held: list[str]) -> list[dict]:
    """The fact-unanswered errors of the declared facts without a kept reason and the candidate-unanswered errors of
    the held candidates without an answer, or answered keep without a reason."""
    return []
