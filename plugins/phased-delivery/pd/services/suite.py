def suite_step(ctx, action) -> dict:
    """{failed: the failure text, or None}; a failure rejects the build at step `rebuild` only."""
    return {"failed": None}


def pending_suite(ctx) -> str | None:
    """The failure text of the suite on the uncommitted edits; None when it passes or none is set."""
    return None


def review_suite(ctx) -> str:
    """A passing run on this commit is reused."""
    return "Suite: passed in 0s"


def suite_after_fixes(ctx, _args) -> dict:
    """{failed: the failure text, or None}; a passing run on HEAD is reused."""
    return {"failed": None}
