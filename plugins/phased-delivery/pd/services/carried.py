def settle_failed(ctx, keys: list[tuple], reason: str, open_choice: bool) -> list[tuple]:
    """Records `unresolved` for the carried findings of keys, each (pass, round, index); returns the keys left to the
    usual path: other findings, open choices and outside failures."""
    raise NotImplementedError


def undo_revision(ctx, before: dict[str, dict]) -> None:
    """Restores the plan files' authored content from before, plan_docs' answer taken before the revision; removes the
    stage files the revision added and keeps the records."""
    raise NotImplementedError


def restore_committed(ctx, sid: str, brief: dict) -> None:
    """Commits stage sid's committed code with brief at a new revision, gated with no model call; Halt if the gate
    fails."""
    raise NotImplementedError
