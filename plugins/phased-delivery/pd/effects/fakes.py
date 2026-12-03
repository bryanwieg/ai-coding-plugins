"""Fakes of the effects for tests: a clock that moves only when told, scripted commands and scripted model calls."""

import math
from typing import NamedTuple

from pd.effects.models import CallResult
from pd.effects.system import Clock, Completed, Proc, Runner


class FakeClock(Clock):
    """Time that starts at start and moves only by advance or sleep."""

    def __init__(self, start: float = 0.0):
        self.t = start

    def advance(self, seconds: float) -> None:
        self.t += seconds

    def now(self) -> float:
        return self.t

    def monotonic(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.advance(seconds)


class Spawn(NamedTuple):
    """A spawned command's script: output lines (str) and silences (seconds), then its exit status."""
    lines: list
    code: int = 0


class FakeProc(Proc):
    """A process that prints its script's lines; each silence yields None per tick and advances the clock."""

    def __init__(self, clock: FakeClock, script: Spawn):
        self.clock = clock
        self.script = script
        self.stopped = False

    def lines(self, tick: float):
        for item in self.script.lines:
            if self.stopped:
                return
            if isinstance(item, str):
                yield item
                continue
            for _ in range(math.ceil(item / tick)):
                self.clock.advance(tick)
                yield None
                if self.stopped:
                    return

    def stop_group(self) -> None:
        self.stopped = True

    def wait(self) -> int:
        return self.script.code


class FakeRunner(Runner):
    """Each run gives the next scripted Completed and each spawn the next scripted Spawn, in script order.

    calls records every command as (cmd, cwd, env, stdin).
    """

    def __init__(self, clock: FakeClock, script: list):
        self.clock = clock
        self.completed = [x for x in script if isinstance(x, Completed)]
        self.spawned = [x for x in script if isinstance(x, Spawn)]
        self.calls = []

    def run(self, cmd, cwd, env=None, stdin=None, timeout=None) -> Completed:
        self.calls.append((cmd, cwd, env, stdin))
        return self.completed.pop(0)

    def spawn(self, cmd, cwd, env, stdin) -> FakeProc:
        self.calls.append((cmd, cwd, env, stdin))
        return FakeProc(self.clock, self.spawned.pop(0))


class FakeModels:
    """Each call gives the next scripted CallResult; calls records each call's arguments."""

    def __init__(self, results: list[CallResult]):
        self.results = list(results)
        self.calls = []

    def call(self, guide, inputs, reference, pair, folder, limits) -> CallResult:
        self.calls.append({"guide": guide, "inputs": inputs, "reference": reference, "pair": pair,
                           "folder": folder, "limits": limits})
        return self.results.pop(0)
