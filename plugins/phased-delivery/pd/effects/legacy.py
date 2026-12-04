"""The one temporary bridge to the old scripts: the packet, the context pack, the rendering of plan.md and
phase.md and the phase check, all from today's plan-check.py. Plan 2 replaces this module and deletes it."""

import functools
import importlib.util
import os
import sys

from pd.effects.system import Runner

PLAN_CHECK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts", "plan-check.py")


def snapshot_driver(plugin_dir: str) -> str:
    """The old driver script in plugin_dir, a plugin snapshot from before the cutover."""
    return os.path.join(plugin_dir, "scripts", "run-phase.py")


@functools.cache
def _plan_check():
    """plan-check.py, loaded once in-process as run-phase.py loads it."""
    spec = importlib.util.spec_from_file_location("plan_check", PLAN_CHECK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Legacy:
    """plan-check.py behind one interface: in-process calls, and the phase check as a process through runner."""

    def __init__(self, runner: Runner):
        self.runner = runner

    def packet(self, plan_dir: str, sid: str, repo: str) -> str | None:
        """The stage packet of sid; None when sid is not a stage of the plan."""
        return _plan_check().packet(plan_dir, sid, repo)

    def pack(self, plan_dir: str, sids: list[str], repo: str, base: str, **options) -> str:
        """The context pack of the stages sids, its diff since base; options: plan_check.pack's cap and
        function_context, each its default when left out."""
        return _plan_check().pack(plan_dir, sids, repo, base, **options)

    def render_plan(self, plan_dir: str) -> list[str]:
        """Re-render plan.md and every phase.md from the JSON as it is; the paths written."""
        return _plan_check().render_plan(plan_dir)

    def check_phase(self, plan_dir: str, repo: str, phase: str) -> tuple[int, list[str]]:
        """(exit, lines) of plan-check.py --phase: its output and error lines, the halt detail the driver gives."""
        r = self.runner.run([sys.executable, PLAN_CHECK, plan_dir, "--repo", repo, "--phase", phase], os.getcwd())
        return r.code, (r.out + r.err).strip().splitlines()
