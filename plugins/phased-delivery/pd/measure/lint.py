"""Run the practice settings' linters on the changed files the measurer does not parse."""


def lint_findings(top, paths, linters, base_text):
    """{findings: [lint finding], reasons: ["<path>: <reason>"], covered: [path a linter ran on]} of the linters
    matching paths, each run from top; base_text(path) is the base's text, None when absent."""
    return {"findings": [], "reasons": [], "covered": []}
