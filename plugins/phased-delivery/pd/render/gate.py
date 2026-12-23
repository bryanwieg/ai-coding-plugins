"""The lines the gate prints to stderr while it checks a stage: each check's command, output and exit, the
checks reused from the builder's run, and the measurer's findings and unmeasured paths, as build-check prints them;
and a stage commit's usage and earlier-attempt trailers."""

import json

from pd.render.feed import feed_label


def check_line(stage: str, text: str) -> str:
    """A line of stage's check stream: "$ <cmd>", an output line, or "exit N"."""
    return f"{feed_label(f'check-{stage}')} {text}"


def reused_line(stage: str, cmd: str) -> str:
    """The line naming a check of stage recorded from the builder's run instead of run again."""
    return check_line(stage, f"reused $ {cmd}")


def measure_lines(stage: str, found: dict) -> list[str]:
    """The measurer's result for stage: one line per finding as JSON, then one per path it could not measure."""
    label = feed_label(f"measure-{stage}")
    return ([f"{label} {json.dumps(f)}" for f in found["findings"]]
            + [f"{label} not measured: {path}" for path in found["not_measured"]])


def usage_trailers(x: dict) -> list[str]:
    """The stage commit's usage trailers for its accepted attempt x."""
    return [f"Tokens: {_count(x['tokens'])}", f"Cost: {_amount(x['cost'])}", f"Tool-Calls: {_count(x['tool_calls'])}",
            f"Seconds: {_count(x.get('seconds'))}", f"Beyond-Pack: {_count(x.get('beyond_pack'))}",
            f"Test-Runs: {_count(x.get('test_runs'))}", f"Output-Tokens: {_count(x.get('output_tokens'))}",
            f"Model-Seconds: {_count(x.get('model_seconds'))}"]


def earlier_line(y: dict) -> str:
    """The stage commit's trailer for its earlier, not accepted attempt y."""
    return f"Earlier-Attempt: {y['model']} {y['effort']} {_count(y['tokens'])} {y.get('seconds', '?')}s " \
        f"{' '.join(y['why'].split())}"


def _amount(x):
    return "unknown" if x is None else f"{x:.2f}"


def _count(x):
    return "unknown" if x is None else str(int(x))
