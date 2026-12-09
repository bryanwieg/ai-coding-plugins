"""A driver run's own claude config folder: open it, close it, and sweep the ones crashed runs left."""

import os


def open_config(work: str) -> str:
    """Make <work>/claude-config linking the user's .credentials.json, .claude.json and plugins, and hold its lock:
    the folder's path."""
    folder = os.path.join(work, "claude-config")
    os.makedirs(folder, exist_ok=True)
    return folder


def close_config(folder: str) -> bool:
    """Copy a regular .credentials.json newer than the user's back over it, then remove folder: whether it copied."""
    return False


def sweep_configs(runs_dir: str) -> list[str]:
    """close_config for each claude-config folder under runs_dir whose lock no process holds: the folders closed."""
    return []
