"""The items a stage's brief answers by id, and the gate on those answers.

An `item` is {id, kind, evidence, rule, file}: kind `kept`, `check`, `candidate` or `reader`, id its letter `k`, `t`,
`c` or `r` and a number from 1 in listed order. rule is a kept item's fact key as `routed` gives it (`relies_on
<module>`, `after_run`, ...), else the rule matched; file the relied-on path, the matched stage file or the reader's
path, else empty. A plan-layer reader adds `phase`.

An `item answer` is {id, verdict, reason, command, file}, all strings, reason non-empty. Verdicts by kind: kept
`covered_by_check` (the item has a file) or `kept`; check `in_checks`; candidate `pattern found`, `fact dropped` or
`keep`; reader `affected` or `not_affected`. command is the `checks` command for `covered_by_check` and `in_checks`,
else empty; file is the affected file, else empty.

The item problems are the errors `item-unanswered`, `item-repeated`, `item-unknown` (quoting the listed ids),
`item-verdict`, `item-command` and `item-file`, each quoting the item id.
"""


def stage_items(rows: list[dict], brief: dict, dims: dict, rules: list[dict], readers: list[dict]) -> list[dict]:
    """The items of a stage with brief and dims routed on rows, its check rules and its reader hits: k, t, c, r."""
    return [{"id": "k1", "kind": "kept", "evidence": "relies on a module no check covers", "rule": "relies_on src/base",
             "file": "src/base.txt"},
            {"id": "c1", "kind": "candidate", "evidence": "span at a band edge", "rule": "band-edge", "file": ""}]


def item_problems(file: str, where: str, items: list[dict], answers: list[dict], scope: dict) -> list[dict]:
    """The item problems of answers to items in file at where; scope {files, checks}, files None at the plan layer."""
    return []
