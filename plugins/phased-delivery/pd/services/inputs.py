"""The inputs of each model call: the items inlined in the prompt and the reference text for context.md."""


def call_inputs(ctx, sid: str | None, kind: str, extra: list[str]) -> tuple[list[str], str | None]:
    """(inline items, reference text or None) of a call of kind for stage sid (None for a phase-wide call), with
    the extra lines the loop adds, such as a failed try's patch."""
    raise NotImplementedError("call_inputs: built by 04.6")
