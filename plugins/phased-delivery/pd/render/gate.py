import json

from pd.render.feed import feed_label


def check_line(stage: str, text: str) -> str:
    """A line of stage's check stream: "$ <cmd>", an output line, or "exit N"."""
    return f"{feed_label(f'check-{stage}')} {text}"


def reused_line(stage: str, cmd: str) -> str:
    """The line naming a check of stage recorded from the builder's run instead of run again."""
    return check_line(stage, f"reused $ {cmd}")


def measure_lines(stage: str, found: dict) -> list[str]:
    label = feed_label(f"measure-{stage}")
    return ([f"{label} {json.dumps(f)}" for f in found["findings"]]
            + [f"{label} not measured: {path}" for path in found["not_measured"]])


def similar_lines(stage: str, pairs: list[dict], not_compared: list[str]) -> list[str]:
    label = feed_label(f"similar-{stage}")
    return ([f"{label} {p['file']}:{p['line']} {p['name']} resembles {p['match_file']}:{p['match_line']} "
             f"{p['match_name']}, score {p['score']}" for p in pairs]
            + [f"{label} not compared: {path}" for path in not_compared])


def usage_trailers(x: dict) -> list[str]:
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
