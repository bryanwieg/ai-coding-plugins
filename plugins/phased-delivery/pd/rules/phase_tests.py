import ast
import itertools

from pd.measure.python_items import defs
from pd.rules.gate import TEST_DEF


def stage_tests(stages: dict) -> tuple[list[str], list[str]]:
    """(test files, outcome ids) of the tests the briefs of the stages of kind `tests` write."""
    briefs = [s["brief"] for s in stages.values() if s["brief"].get("kind") == "tests"]
    written = [t for t in itertools.chain.from_iterable(b.get("tests", []) for b in briefs) if t["action"] == "writes"]
    outcomes = sorted({t["outcome"] for t in written if "outcome" in t})
    return sorted({t["test"].strip("`").split("::", 1)[0] for t in written}), outcomes


def writer_problems(report: dict, outcomes: list[str], assertions: dict[str, list[str]], refused: list[str],
                    covered: tuple[str, ...] | list[str] = ()) -> list[str]:
    """The refusals of the cases the writer added, then one line per reported test that is no new test, per assertion
    of a test (assertions: {selector: [line]}) no part lists, and per outcome in none of the tests, covered and
    skipped lists of the writer's report nor in covered, the outcomes the phase's tests stages cover. Invalid skip
    reasons follow."""
    listed = {t["test"]: _asserted(t) for t in report.get("tests", [])}
    # a wrong id makes every assertion of the real test look unlisted, so name the ids the driver expects
    unlisted = [f"no new test is named {t}; name each test as one of: {', '.join(assertions) or 'none'}"
                for t in listed if t not in assertions]
    for key, lines in assertions.items():
        unlisted += [f"assertion not accounted for: {key} {line.strip()}" for line in lines
                     if line.strip() not in listed.get(key, set())]
    named = _named(report) | set(covered)
    missing = [f"outcome in none of tests, covered or skipped: {o}" for o in outcomes if o not in named]
    invalid_skips = [f"outcome {entry['outcome']} skipped for an unlisted reason: {entry['why']!r}"
                     for entry in report.get("skipped", []) if not _valid_skip_reason(entry["why"])]
    return refused + unlisted + missing + invalid_skips


def _valid_skip_reason(reason: str) -> bool:
    prefix = "no value: "
    if reason.startswith(prefix):
        return bool(reason[len(prefix):].strip())
    return reason in ("later phase", "loud", "below the limit: rank b", "below the limit: rank c", "no deciding code")


def reviewer_verdicts(report: dict, tests: list[str]) -> dict[str, dict]:
    """{selector: its report entry} per new test in tests, in their order; a test the report leaves out is keep,
    an entry naming no new test is dropped."""
    entries = {entry["test"]: entry for entry in report.get("tests", [])}
    return {t: entries.get(t) or {"test": t, "verdict": "keep", "failed": [], "cut": [], "reason": ""} for t in tests}


def drop_test(path: str, text: str, name: str) -> str:
    """text without the Python or Go test function name, its selector after the path, with the blank lines before it.
    A bare name no top-level Python function has is that of the one method so named. ValueError when text defines no
    such test or several that name could select."""
    span = _python_span if path.endswith(".py") else _go_span
    (first, last), filler = span(path, text, name)
    lines = text.splitlines(keepends=True)
    blanks = len(list(itertools.takewhile(lambda line: not line.strip(), reversed(lines[:first]))))
    return "".join(lines[:first - blanks] + filler + lines[last + 1:])


def _python_span(path, text, name):
    """The first and last line index of the function name selects, its decorators included, and the `pass` line that
    keeps its block valid when the function is the block's only statement."""
    tree = ast.parse(text, path)
    node = _python_test(path, tree, name)
    alone = any(p is not tree and [node] in _blocks(p) for p in ast.walk(tree))
    line = text.splitlines()[node.lineno - 1]
    indent = line[:len(line) - len(line.lstrip())]
    first = min([node.lineno] + [d.lineno for d in node.decorator_list]) - 1
    return (first, node.end_lineno - 1), [f"{indent}pass\n"] if alone else []


def _python_test(path, tree, name):
    found = [(q.replace(".", "::"), node) for q, node in defs(tree.body, "") if not isinstance(node, ast.ClassDef)]
    exact = [node for q, node in found if q == name]
    matches = exact or [node for q, node in found if q.split("::")[-1] == name]
    if len(matches) != 1:
        raise ValueError(f"{path} defines {'several tests' if matches else 'no test'} {name}")
    return matches[0]


def _blocks(node):
    return [getattr(node, field, None) for field in ("body", "orelse", "finalbody")]


def _go_span(path, text, name):
    """The func line index of name and the index of its closing brace line, and no filler lines."""
    starts = [text.count("\n", 0, m.start()) for m in TEST_DEF.finditer(text) if name in m.groups()]
    if not starts:
        raise ValueError(f"{path} defines no test {name}")
    lines, start = text.splitlines(), starts[0]
    # shortcut: assumes gofmt layout (closing brace alone at column 0), upgrade to a Go parser if tests are not gofmt'd
    one_line = lines[start].rstrip().endswith("}")
    return (start, start if one_line else next(i for i in range(start, len(lines)) if lines[i].startswith("}"))), []


def _asserted(test):
    lines = set()
    for part in test.get("parts", []):
        lines |= {line.strip() for line in part.get("asserts", [])}
    return lines


def _named(report):
    named = {entry["outcome"] for entry in report.get("covered", []) + report.get("skipped", [])}
    for test in report.get("tests", []):
        named |= set(test.get("outcomes", []))
    return named
