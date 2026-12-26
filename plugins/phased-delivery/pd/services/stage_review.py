def review_stage(ctx, action) -> dict:
    """{verdict: commit or build, run}. While run["saved"] holds the action's stage, which lasts from its revision to its
    commit, the caller sends op restore instead of a second revise."""
    return {"verdict": "commit", "run": action.args["run"]}
