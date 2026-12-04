"""The context pack text from its sections, under its cap."""


def render_pack(sections: dict, kept: list, left: list, definitions: list[str]) -> str:
    """The pack text from its sections: not_found, helpers, headroom, design, changes and plan changes."""
    raise NotImplementedError


def fit_pack(sections: dict, kept: list, left: list, definitions: list[str], cap: int) -> str:
    """Leaves Definitions out, then the largest design section, then the largest excerpt, until the pack fits."""
    raise NotImplementedError
