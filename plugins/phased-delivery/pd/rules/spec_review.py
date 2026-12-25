def spec_items(text: str, rules: list[str]) -> tuple[list[dict], list[str]]:
    """(the spec's outcomes and decisions, one message per format fault); rules are the rule files' texts."""
    return [], []


def items_to_judge(items: list[dict], entries: list[dict]) -> tuple[list[dict], list[dict]]:
    """(the items to send to the reviewer, each with its earlier verdict, the items the user settled)."""
    return [], []


def verdict_problems(answer: list[dict], asked: list[dict], text: str, rules: list[str]) -> list[dict]:
    return []


def unsettled_detail(items: list[dict], entries: list[dict]) -> str | None:
    """The halt detail; None when every item is settled."""
    return None


def trimmed_items(entries: list[dict]) -> list[dict]:
    """The cut and smaller entries whose same item text got no later keep, oldest first."""
    return []
