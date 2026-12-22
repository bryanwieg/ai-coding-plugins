"""The AGENTS table: one guide per agent, every shared-guidance file shared, no planning agent naming another guide,
no guide written for whoever dispatches the call."""
import os

from pd.data.agents import AGENTS
from pd.data.plan import LAYERS

SHARED_DIR = os.path.join(os.path.dirname(os.path.normpath(os.path.dirname(AGENTS["plan"][1][0]))), "shared-guidance")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def test_every_agent_has_exactly_one_guide():
    for kind, entry in AGENTS.items():
        assert len(entry) == 2, kind
        guide, shared = entry
        assert isinstance(guide, str) and os.path.isfile(guide), kind
        assert os.path.basename(os.path.dirname(guide)) != "shared-guidance", kind
        for path in shared:
            assert os.path.dirname(path) == SHARED_DIR, (kind, path)


def test_every_shared_file_is_declared_for_two_agents():
    on_disk = sorted(n for n in os.listdir(SHARED_DIR) if n.endswith(".md"))
    assert on_disk
    for name in on_disk:
        users = [k for k, (_, shared) in AGENTS.items() if os.path.join(SHARED_DIR, name) in shared]
        assert len(users) >= 2, (name, users)
    for kind, (_, shared) in AGENTS.items():
        for path in shared:
            assert os.path.isfile(path), (kind, path)


def test_planning_agent_files_name_no_other_guide():
    for kind in LAYERS:
        guide, shared = AGENTS[kind]
        others = {os.path.basename(g) for k, (g, _) in AGENTS.items() if g != guide}
        for path in (guide, *shared):
            text = read(path)
            found = sorted(name for name in others if name in text)
            assert not found, (kind, os.path.basename(path), found)


def test_what_an_agent_is_given_never_tells_it_to_pass_the_work_on():
    # Codex reviewers followed "Give this file to a new subagent" and routed and started a reviewer of their own
    for kind, (guide, shared) in AGENTS.items():
        for path in (guide, *shared):
            text = read(path).lower()
            found = [words for words in ("give this file", "subagent", "select-models.py") if words in text]
            assert not found, (kind, os.path.basename(path), found)
