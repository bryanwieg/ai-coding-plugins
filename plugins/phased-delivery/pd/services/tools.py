import math
import os
import shlex
import shutil
from types import SimpleNamespace
from typing import NamedTuple

from pd.effects import usage
from pd.effects.models import Models
from pd.effects.system import Clock, Git, Runner
from pd.rules.availability import UNAVAILABLE
from pd.rules.split import TOOLS
from pd.services.models import (MODELS_TABLE, PLUGIN, SCREEN_KEEP, NoEntry, NoStandardRow, Routing,
                                offered_rows, recent_streams)

CLAUDE, CODEX = TOOLS
_ENABLE = {CLAUDE: "AI_CLAUDE", CODEX: "AI_CODEX"}
_OUT_DELAY = 900
_SELECT = os.path.join(PLUGIN, "scripts", "select-models.py")


class ToolStatus(NamedTuple):
    reason: str | None
    until: float | None
    windows: dict[str, tuple[float, float]]
    fix: str | None = None


class RunTools:
    def __init__(self, available: str, table: str, work: str, clock: Clock):
        self.available = available
        # what a fix names: the file, and whether models.md is written beside it
        self.fix_file, self.fix_picks = available, True
        self.table = table
        self.work = work
        self.clock = clock
        self._screen = (-math.inf, {})
        self._held: dict[str, ToolStatus] = {}

    def status(self) -> dict[str, ToolStatus]:
        now = self.clock.now()
        return {tool: self._status(tool, now) for tool in TOOLS}

    def mark_out(self, tool: str, reason: str, resets_at: float | None) -> None:
        now = self.clock.now()
        if reason == "signed-out" and not is_off(tool) and self._sign_in_reason(tool, now) is None:
            reason = "cannot-run"
        ends = UNAVAILABLE[tool][reason].ends
        if ends == "reading":
            return
        until = None if ends == "run" else now + _OUT_DELAY
        reset = _finite(resets_at)
        if ends == "reset" and reset is not None and reset > now:
            until = reset
        held = self._held.get(tool)
        if held is None or (held.until is not None and (until is None or until > held.until)):
            self._held[tool] = ToolStatus(reason, until, {})

    def week(self) -> tuple:
        readings = self._claude_readings(self.clock.now(), for_week=True)
        used, resets_at = next((windows["seven_day"] for _, windows in readings if "seven_day" in windows),
                               (None, None))
        fable = None if is_off(CLAUDE) else self._screen[1].get("fable_week", (None, None))[0]
        return used, resets_at, fable

    def _status(self, tool: str, now: float) -> ToolStatus:
        if is_off(tool):
            return ToolStatus("off", None, {})
        try:
            offered_rows(self.available, self.table, tool)
        except ValueError as error:
            return ToolStatus("no-row", None, {}, self._no_row_fix(tool, error))
        if tool == CLAUDE:
            reason = usage.claude_sign_in()
            readings = [] if reason else self._claude_readings(now)
        else:
            reason, windows = usage.codex_reading(now)
            readings = [(now, windows)]
        if reason:
            return ToolStatus(reason, None, {})
        measured = _window_status(readings, now)
        held = self._held.get(tool)
        if held is None:
            return measured
        if held.until is not None:
            if held.until <= now:
                del self._held[tool]
                return measured
            if measured.until is not None and measured.until > held.until:
                return measured
        return held._replace(windows=measured.windows)

    def _no_row_fix(self, tool: str, error: ValueError) -> str:
        """One line that says how to give tool a usable row, its commands runnable from any folder."""
        path = os.path.abspath(self.fix_file)
        custom = os.path.realpath(self.table) != os.path.realpath(MODELS_TABLE)
        table = ["--table", os.path.abspath(self.table)] if custom else []
        picks = [path, "--out", os.path.join(os.path.dirname(path), "models.md")]
        steps = [shlex.join(["python3", _SELECT, *picks, *table])] if self.fix_picks else []
        if isinstance(error, NoEntry):
            problem = f"add a {tool} entry to {path}"
            steps = [shlex.join(["python3", _SELECT, "available", path, *table]), *steps]
        elif isinstance(error, NoStandardRow):
            problem = (f"correct the model id or match and effort of the {tool} entry in {path} so that it offers a"
                       f" standard row of {os.path.abspath(self.table)}, within what the account and session allow")
        else:
            text = " ".join(str(error).replace(self.available, path).splitlines())
            problem = f"correct the input that fails validation for {path}: {text}"
        return "; then ".join([problem, *(f"run `{step}`" for step in steps), "rerun the stopped command"])

    def _sign_in_reason(self, tool: str, now: float) -> str | None:
        if tool == CLAUDE:
            return usage.claude_sign_in()
        return usage.codex_reading(now)[0]

    def _claude_readings(self, now: float, *, for_week: bool = False) -> list[tuple[float, dict]]:
        sources = [usage.status_line_reading(), *map(usage.stream_reading, recent_streams(self.work))]
        readings = [reading for reading in sources if reading and reading[1]]
        if not is_off(CLAUDE):
            newest_at = self._screen[0]
            if not for_week:
                newest_at = max(newest_at, max((written for written, _ in readings), default=-math.inf))
            if now - newest_at >= SCREEN_KEEP:
                self._screen = (now, usage.screen_reading(now))
            readings = [self._screen, *readings]
        return sorted(readings, key=lambda reading: reading[0], reverse=True)


def standalone_context(tmp: str, repo: str, offered: tuple[str, str]) -> SimpleNamespace:
    """What route, reroute and the calls read of a run's context, for calls on repo with their files in tmp. offered
    is the paths of the available file and the models table."""
    available, table = offered
    plan = os.path.join(tmp, "plan")  # apart from repo, whose baseline counts the plan folder's files too
    os.makedirs(plan)
    held = os.path.join(plan, "models-available.json")  # the name route reads in the plan folder
    shutil.copyfile(available, held)
    work = os.path.join(tmp, "calls")
    os.makedirs(work)
    clock = Clock()
    runner, tools = Runner(clock), RunTools(held, table, work, clock)
    tools.fix_file, tools.fix_picks = available, False  # held is a copy for this run, which takes no models.md
    return SimpleNamespace(plan_dir=plan, work=work, clock=clock, git=Git(repo, runner),
                           models=Models(runner, clock, repo), tools=tools,
                           routing=Routing(plan, plan, table, False, work, tools))


def is_off(tool: str) -> bool:
    return os.environ.get(_ENABLE[tool]) == "off"


def _finite(resets_at: float | None) -> float | None:
    return resets_at if resets_at is not None and math.isfinite(resets_at) else None


def _window_status(readings: list[tuple[float, dict]], now: float) -> ToolStatus:
    windows = {}
    until = None
    for key in usage.WINDOWS:
        read = [(written, reading[key]) for written, reading in readings if key in reading]
        timed = [(written, (used, _finite(resets_at))) for written, (used, resets_at) in read]
        live = [(written, window) for written, window in timed if window[1] is None or window[1] > now]
        entries = live or timed  # a passed reading hides no other one; alone, it ranks as a window with no usage
        if not entries:
            continue
        known = next((window for _, window in entries if window[1] is not None), None)
        if known is not None:
            windows[key] = known
        written, (used, resets_at) = entries[0]
        end = resets_at if resets_at is not None else written + _OUT_DELAY
        if used >= usage.LIMIT and end > now:
            until = end if until is None else max(until, end)
    return ToolStatus("at-limit" if until is not None else None, until, windows)
