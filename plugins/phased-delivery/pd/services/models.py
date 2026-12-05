"""Model routing for the driver: the pair of each call, the Fable cap and the weekly Fable record.

Copied from select-models.py's route and check, route_call.py and fable_week.py, reading the files in-process.
"""
import glob
import hashlib
import json
import math
import os
import re
import sys

from pd.data.files import load_json, save_json
from pd.effects import usage
from pd.effects.system import Clock, Git
from pd.rules import routing as rules
from pd.rules.load import needs
from pd.services.load import dimensions

PLUGIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_TABLE = os.path.join(PLUGIN, "routing-table.json")
MODELS_TABLE = os.path.join(PLUGIN, "models.json")
STAGE_BUILDER = os.path.join(PLUGIN, "skills", "implement-in-phases", "stage-builder.md")
# Thinking levels from least to most; thinking is capped at high: higher levels sprawl and loop in real builds.
EFFORT_ORDER = ["minimal", "low", "medium", "high", "xhigh", "max", "ultra"]
THINKING_CAP = "high"
DEFAULT_EFFORT = "default"
TABLE_KEYS = ("format", "fingerprint", "checked", "floors", "candidates")
CANDIDATE_KEYS = ("creator", "model", "effort", "name", "premium", "price_in", "levels", "ranks",
                  "cost_rel", "time_rel")
ROUTED_KEYS = ("name", "premium", "levels", "needs", "cap_tokens", "cap_usd", "why")
RECORD_KEYS = ("resets_at", "used", "rates", "calls")
MODELS_KEYS = ("format", "checked", "source", "candidates")
MODEL_ROW_KEYS = ("model", "effort", "tier", "fast", "premium", "ratings", "cost", "time", "price_in", "price_out")
LOCAL_FIX_LINES = 15  # a fix's finding of size 'local' changes about this many lines


class Routing:
    """Routes the calls of one run over plan_dir's models-available.json, with the routing table at table (None
    for the plugin's), the Fable checks lifted when allow_fable, and the feed's notes in the work folder."""

    def __init__(self, plan_dir: str, phase_dir: str, table: str | None, allow_fable: bool, work: str):
        self.plan_dir = plan_dir
        self.phase_dir = phase_dir
        self.table = table or DEFAULT_TABLE
        self.allow_fable = allow_fable
        self.work = work

    def stale(self) -> str | None:
        """Why models.md no longer matches models-available.json and the table, or None when it does."""
        path = os.path.join(self.plan_dir, "models.md")
        try:
            current = table_line(load_table(self.table), load_observed())
            with open(path, encoding="utf-8") as source:
                recorded = re.search(r"^Table: \S+ observed \S+", source.read(), re.MULTILINE)
        except (OSError, ValueError) as error:
            return str(error)
        if recorded and recorded.group(0) == current:
            return None
        return f"{path} does not match {current}; rerun the selector"

    def premium_cap(self) -> float:
        """The premium dollar cap from the weekly Fable record, saying in the feed why Fable is off."""
        if self.allow_fable:
            return math.inf
        reading = usage.newest(recent_streams(self.work))
        week = reading[1].get("seven_day") if reading else None
        record = load_week(fable_path(), week[1] if week else None)
        phases = len(load_json(os.path.join(self.plan_dir, "plan.json"))["phases"])
        here = self._where()
        cap, why = rules.premium_cap(record, rules.room(record, here["plan"], phases, here["phase"]), False)
        if why:
            print(f"[driver] {why}", file=sys.stderr, flush=True)
        return cap

    def route(self, role: str, needs: dict, request: dict) -> dict:
        """The pair for role with needs and request, as select-models.py route prints it."""
        candidates = offered(os.path.join(self.plan_dir, "models-available.json"), self.table)
        picked = rules.route([c["row"] for c in candidates], role, needs, request, load_observed())
        tool = next(c for c in candidates
                    if c["row"]["model"] == picked["model"] and c["row"]["effort"] == picked["effort"])
        return {**{k: picked[k] for k in ROUTED_KEYS}, "model": tool["tool_model"], "effort": picked["effort"]}

    def charge(self, pair: dict, cost: float | None, stage: str) -> None:
        """Charges a premium pair's cost for stage to the weekly Fable record; a cost unknown (None, a stall) is
        charged the pair's cap, the most it could have cost."""
        spent = pair["cap_usd"] if cost is None else cost
        if not pair["premium"] or not isinstance(spent, (int, float)):
            return
        path = fable_path()
        record = read_week(path) or rules.new_week(None, rules.START_RATES)
        call = {**self._where(), "stage": stage, "model": pair["model"], "effort": pair["effort"], "cost": spent}
        save_week(path, rules.charged(record, call))

    def _where(self) -> dict:
        """The plan and phase a Fable call is charged to: plans are told apart by the plan folder's absolute path."""
        return {"plan": os.path.realpath(self.plan_dir), "phase": os.path.basename(os.path.realpath(self.phase_dir))}


def prompt_tokens(inputs: str) -> int:
    """The estimated tokens of a stage builder's prompt: the builder's directions and inputs."""
    with open(STAGE_BUILDER, encoding="utf-8") as f:
        return len(f.read() + inputs) // 4


def stage_load(brief: dict, git: Git, base: str, inputs: str, found=None) -> dict:
    """{dims, needs}: the load of a build of brief from base with the prompt inputs, or of a fix of the found
    findings, whose change lines come from them."""
    dims = dimensions(brief, git, base)
    lines = dims["change_lines"] if found is None else fix_change_lines(dims, found)
    return {"dims": {**dims, "change_lines": lines}, "needs": needs(dims, prompt_tokens(inputs))}


def fix_change_lines(dims: dict, found: list) -> int:
    local = sum(LOCAL_FIX_LINES for f in found if f.get("size") == "local")
    return local + (dims["change_lines"] if any(f.get("size") != "local" for f in found) else 0)


def config_path(*parts: str) -> str:
    home = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(home, "phased-delivery", *parts)


def fable_path() -> str:
    return config_path("fable-week.json")


def recent_streams(folder: str) -> list[str]:
    """The newest few stream.jsonl files under folder, newest first."""
    paths = glob.glob(os.path.join(folder, "**", "stream.jsonl"), recursive=True)
    return sorted(paths, key=os.path.getmtime, reverse=True)[:3]


def read_week(path: str) -> dict | None:
    """The Fable week record in path, or None when there is none."""
    if not os.path.exists(path):
        return None
    record = load_json(path)
    missing = [k for k in RECORD_KEYS if not isinstance(record, dict) or k not in record]
    if missing:
        raise ValueError(f"{path}: the Fable week record has no key {missing[0]}")
    return record


def load_week(path: str, resets_at: float | None) -> dict:
    """The week's record now; a reset time first known now is kept, so a week created by a charge can end."""
    record = read_week(path)
    week = rules.current(record, resets_at, Clock().now())
    if resets_at is not None and week != record:
        save_week(path, week)
    return week


def save_week(path: str, record: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = path + ".tmp"
    save_json(temp, record)
    # a run stopped mid-write must not leave a record that no later run can read
    os.replace(temp, path)


def load_table(path: str) -> dict:
    if not os.path.exists(path):
        raise ValueError(f"routing table not found: {path}; use the fallback in model-selection.md")
    try:
        table = load_json(path)
    except ValueError as error:
        raise ValueError(f"bad routing table: {error}") from error
    missing = [k for k in TABLE_KEYS if k not in table]
    for i, c in enumerate(table.get("candidates", [])):
        missing += [f"candidates[{i}].{k}" for k in CANDIDATE_KEYS if k not in c]
    if missing:
        raise ValueError(f"bad routing table: {path}: the routing table has no key {missing[0]}")
    return table


def load_observed() -> dict:
    path = config_path("assessments", "observed-levels.json")
    return load_json(path) if os.path.exists(path) else {}


def table_line(table: dict, observed: dict) -> str:
    part = hashlib.sha256(json.dumps(observed.get("candidates", {}), sort_keys=True).encode()).hexdigest() \
        if observed else "none"
    return f"Table: {table['fingerprint']} observed {part}"


def offered(available_path: str, table_path: str) -> list[dict]:
    """The candidates the tool offers after matching, the thinking cap and the model lock."""
    available = load_available(available_path)
    return session_rows(available, build_candidates(available, load_table(table_path)))


def load_available(path: str) -> dict:
    """The models-available.json in path; ValueError when it lacks 'tool' or a non-empty 'models' list."""
    try:
        available = load_json(path)
        if not isinstance(available, dict) or not available.get("models") or not available.get("tool"):
            raise ValueError("needs 'tool' and a non-empty 'models' list")
    except ValueError as error:
        raise ValueError(f"bad available file: {error}") from error
    return available


def session_rows(available: dict, rows: list[dict]) -> list[dict]:
    """The rows subagents may take: all when the tool lets them choose or the user opted in, else the session
    model's."""
    if available.get("subagent_model_choice") == "allowed" or available.get("opted_in"):
        return rows
    session = available.get("session_model")
    if not session:
        raise ValueError("bad available file: subagents inherit the session model here, so"
                         " 'session_model' is required")
    return [r for r in rows if r["tool_model"] == session]


def build_candidates(available: dict, table: dict) -> list[dict]:
    rows_by_base = {}
    for row in table["candidates"]:
        rows_by_base.setdefault(row["model"], []).append(row)
    bases = {name: max((r["released"] or "") for r in rows) for name, rows in rows_by_base.items()}
    candidates = []
    for entry in available["models"]:
        rows = rows_by_base.get(match_model(entry, bases), [])
        candidates += [{"tool_model": entry["id"], "effort": row["effort"], "row": row} for row in rows
                       if row["effort"] in efforts_of(entry) and effort_allowed(row["effort"])]
    return candidates


def match_model(entry: dict, released: dict) -> str | None:
    """The table model the tool's entry names, or None when none or several match; released: each table model's
    newest release date."""
    if entry.get("match"):
        return entry["match"] if entry["match"] in released else None
    wanted = normalize(entry["id"])
    exact = [b for b in released if normalize(b) == wanted]
    if len(exact) == 1:
        return exact[0]
    tokens = set(wanted.split("-"))
    partial = [b for b in released if tokens <= set(normalize(b).split("-"))]
    # A short name may only pick the newest version of one model family ("opus" -> newest Opus).
    families = {tuple(t for t in normalize(b).split("-") if not t.isdigit()) for b in partial}
    newest = max((released[b] for b in partial), default="")
    latest = [b for b in partial if released[b] == newest]
    return latest[0] if len(families) == 1 and len(latest) == 1 else None


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def efforts_of(entry: dict) -> set[str]:
    return {re.sub(r"[^a-z0-9]+", "", e.lower()) if e else DEFAULT_EFFORT
            for e in entry.get("efforts", [])} | {DEFAULT_EFFORT}


def effort_allowed(effort: str) -> bool:
    return effort == DEFAULT_EFFORT or (
        effort in EFFORT_ORDER and EFFORT_ORDER.index(effort) <= EFFORT_ORDER.index(THINKING_CAP))


def load_models(path: str) -> dict:
    """The models.json table in path; ValueError naming the file and the first missing key."""
    table = load_json(path)
    rows = table.get("candidates", []) if isinstance(table, dict) else []
    missing = [k for k in MODELS_KEYS if not isinstance(table, dict) or k not in table]
    for i, row in enumerate(rows):
        missing += [f"candidates[{i}].{k}" for k in MODEL_ROW_KEYS if k not in row]
    if missing:
        raise ValueError(f"{path}: the models table has no key {missing[0]}")
    return table


def offered_rows(available_path: str, table_path: str) -> list[dict]:
    """The table rows the tool offers, each with the tool's model name as tool_model."""
    available = load_available(available_path)
    rows = []
    for row in load_models(table_path)["candidates"]:
        entry = next((e for e in available["models"] if names_row(e, row)), None)
        rows += [{**row, "tool_model": entry["id"]}] if entry else []
    kept = session_rows(available, rows)
    if all(r["premium"] for r in kept):
        raise ValueError(f"{available_path} offers no standard row of {table_path}")
    return kept


def names_row(entry: dict, row: dict) -> bool:
    """Whether the tool's entry names the row's model, by its match or else its id, at an effort it lists."""
    name = normalize(entry.get("match") or entry["id"])
    return (name == row["model"] or row["model"] in name.split("-")) and row["effort"] in efforts_of(entry)


def week_reading(streams: list[str]) -> tuple[float | None, float | None]:
    """The weekly used percent and reset time of the newest usage reading, (None, None) when there is none."""
    reading = usage.newest(streams)
    return reading[1].get("seven_day", (None, None)) if reading else (None, None)


def fingerprint(table: dict) -> str:
    """The sha256 of the table's candidates."""
    return hashlib.sha256(json.dumps(table["candidates"], sort_keys=True).encode()).hexdigest()
