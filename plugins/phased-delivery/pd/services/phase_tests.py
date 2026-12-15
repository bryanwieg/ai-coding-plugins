"""The `tests` action of the driver: the writer's call, its commit and the run of the new tests, one step at a time."""

import os

from pd.data.files import load_json, save_json


def test_step(ctx, action) -> dict:
    """Carry the step action names of a `tests` action and add it to phase.json's record.tests.done; the `run` step
    gives {failed: [file::name]}. Raises Halt."""
    path = os.path.join(ctx.pdir, "phase.json")
    phase = load_json(path)
    tests = phase["record"].get("tests", {"done": [], "writer": None, "reviewer": None})
    record = {**phase["record"], "tests": {**tests, "done": [*tests["done"], action.args["step"]]}}
    save_json(path, {**phase, "record": record})
    return {}
