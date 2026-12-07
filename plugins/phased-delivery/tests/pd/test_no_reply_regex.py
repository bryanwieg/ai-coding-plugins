"""O4: no driver module reads a model's reply: none holds a reply marker the old reads matched."""
from pathlib import Path
import re

PD = Path(__file__).resolve().parents[2] / "pd"
DRIVER = ["effects/models.py", "services/calls.py", "services/inputs.py", "services/review_fix.py",
          "services/run_phase.py", "services/audit.py", "rules/driver.py", "rules/review.py"]
MARKERS = ["Result:", "Verdict:", "Process:", "**Handoff**", "PROCESS", "_STOPPED"]


def whole(marker):
    """marker as a whole token, so `-> CallResult:` does not hold `Result:`."""
    end = r"(?!\w)" if re.match(r"\w", marker[-1]) else ""
    return re.compile(r"(?<!\w)" + re.escape(marker) + end)


def test_no_reply_markers_in_driver_code():
    found = [(name, m) for name in DRIVER for m in MARKERS if whole(m).search((PD / name).read_text())]
    assert found == []
