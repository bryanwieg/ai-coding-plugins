"""The Helpers, Definitions, Headroom, Design text and Plan changes sections of a context pack."""

from pd.services.sources import Git


def sections(plan_dir: str, git: Git, base: str, files: list[dict]) -> dict[str, list[str]]:
    """{helpers, definitions, headroom}: each a list of lines, ["none"] when empty; files are the briefs'."""
    raise NotImplementedError


def design_sections(repo: str, docs: dict, quoted: list[dict]) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """([(text, [name])] of each quoted section found, [names not found]); a name is `<doc>: <section>`."""
    raise NotImplementedError


def plan_changes(git: Git, phases: list, briefs: list[dict]) -> list[str]:
    """For docs briefs, the paths changed since the first phase's start commit; else []; ValueError when git fails."""
    raise NotImplementedError
