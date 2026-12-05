"""The context pack text from its sections, under its cap."""

OMITTED = ["omitted (over the cap)"]


def render_pack(sections: dict, kept: list, left: list, definitions: list[str] | None) -> str:
    """The pack text from its sections: not_found, helpers, headroom, design, changes and plan changes; helpers,
    headroom or definitions None are left out with their heading."""
    left_out = [f"- `{w}`" for w in left] or ["none"]
    design = [t for t, _ in sections["design"]] or ["none"]
    excerpts = [t for t, _ in kept] or ["none"]
    plan_changes = ["", "Plan changes:"] + sections["plan_changes"] if sections["plan_changes"] else []
    given = [(name, lines) for name, lines in (("Helpers", sections["helpers"]), ("Definitions", definitions),
                                               ("Headroom", sections["headroom"])) if lines is not None]
    return "\n".join(["Context pack:", "", "Not found:"] + sections["not_found"]
                     + [x for name, lines in given for x in ["", f"{name}:", *lines]]
                     + ["", "Design text:"] + design + ["", "Excerpts:"] + excerpts + [""] + sections["changes"]
                     + plan_changes + ["", "Left out (over the cap):"] + left_out) + "\n"


def fit_pack(sections: dict, kept: list, left: list, definitions: list[str] | None, cap: int) -> str:
    """Leaves the largest design section out, then the largest excerpt, then Definitions, until the pack fits.

    Definitions go last: they are the contracts a builder or reviewer checks the code against, and the left-out
    list names each excerpt so it can still be opened."""
    text = render_pack(sections, kept, left, definitions)
    if len(text) <= cap or (not kept and not sections["design"] and definitions in (OMITTED, None)):
        return text
    if sections["design"]:
        rest, names = _without_largest(sections["design"])
        return fit_pack({**sections, "design": rest}, kept, left + names, definitions, cap)
    if kept:
        rest, names = _without_largest(kept)
        return fit_pack(sections, rest, left + names, definitions, cap)
    return fit_pack(sections, kept, left, OMITTED, cap)


def _without_largest(blocks):
    """The (text, names) blocks less the one with the longest text, and that one's names."""
    largest = max(blocks, key=lambda k: len(k[0]))
    return [k for k in blocks if k is not largest], largest[1]
