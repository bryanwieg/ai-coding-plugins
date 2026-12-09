"""Claude session files: delete a session's transcript and folder under the config's projects folder."""


def delete_session(repo: str, session_id: str) -> list[str]:
    """Remove <CLAUDE_CONFIG_DIR or ~/.claude>/projects/<repo slug>/<session_id>.jsonl and its <session_id>/
    folder: the paths removed."""
    return []


def sweep_sessions(runs_dir: str, repo: str) -> list[str]:
    """delete_session for each id a session.json under runs_dir records whose file still exists: the ids deleted."""
    return []
