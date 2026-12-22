"""Model routing for the driver: the pair of each call by role and pick from models.json, the Fable cap and the weekly Fable
record.

The Fable cap and record are copied from route_call.py and fable_week.py, reading the files in-process.
"""
import glob
import hashlib
import json
import math
import os
import re
import sys
from typing import TYPE_CHECKING

from pd.data.files import load_json, save_json
from pd.effects import usage
from pd.effects.system import Clock, Git
from pd.render.feed import EFFORT_LETTERS, feed_label
from pd.rules import routing as rules
from pd.rules.load import needs
from pd.rules.tiers import PASS_NEEDS, choose, tier0_fast
from pd.services.load import by_driver, dimensions

if TYPE_CHECKING:
    from pd.services.tools import RunTools

PLUGIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODELS_TABLE = os.path.join(PLUGIN, "models.json")
SELECTOR = "python3 -m pd.cli.select_models"
STAGE_BUILDER = os.path.join(PLUGIN, "skills", "implement-in-phases", "stage-builder.md")
DEFAULT_EFFORT = "default"
RECORD_KEYS = ("resets_at", "used", "rates", "calls")
MODELS_KEYS = ("format", "checked", "source", "candidates")
MODEL_ROW_KEYS = ("tool", "model", "effort", "step", "fast", "premium", "ratings", "cost", "time", "price_in", "price_out")
# a codex row also prices its cached input: the driver computes Codex's dollars, where claude reports its own
TOOL_ROW_KEYS = {"codex": ("price_cached_in",)}
SCREEN_KEEP = 300  # seconds a /usage reading is used before it is read again
LOCAL_FIX_LINES = 15  # a fix's finding of size 'local' changes about this many lines


class Routing:
    """Routes the calls of one run over plan_dir's models-available.json, with the models table at table (None
    for the plugin's), the Fable checks lifted when allow_fable, and the feed's notes in the work folder."""

    def __init__(self, plan_dir: str, phase_dir: str, table: str | None, allow_fable: bool, work: str, tools: "RunTools"):
        self.plan_dir = plan_dir
        self.phase_dir = phase_dir
        self.table = table or MODELS_TABLE
        self.allow_fable = allow_fable
        self.work = work
        self.tools = tools
        self.screen = (-math.inf, {})  # (read at, the /usage reading)

    def stale(self) -> str | None:
        """Why models.md no longer matches the table's fingerprint, or None when it does."""
        path = os.path.join(self.plan_dir, "models.md")
        try:
            current = f"Table: {fingerprint(load_models(self.table))}"
            with open(path, encoding="utf-8") as source:
                lines = source.read().splitlines()
        except (OSError, ValueError) as error:
            return str(error)
        return None if current in lines else f"{path} does not match {current}; rerun {SELECTOR}"

    def premium_cap(self) -> float:
        """The premium dollar cap from the weekly Fable record, saying in the feed why Fable is off; a planning
        Routing, made with the plan folder as its phase, is capped as one phase and reads no plan.json, which level 1
        has not written yet."""
        if self.allow_fable:
            return math.inf
        now = Clock().now()
        used, resets_at, fable = self.week(now)
        record = load_week(fable_path(), resets_at)
        phases = 1 if self._planning() else len(load_json(os.path.join(self.plan_dir, "plan.json"))["phases"])
        here = self._where()
        pace = rules.pace_room(used, resets_at, now)
        room = rules.room(record, here["plan"], phases, here["phase"], pace)
        cap, why = rules.premium_cap(record, room, False, pace, fable)
        if why:
            print(f"{feed_label('driver')} {why}", file=sys.stderr, flush=True)
        return cap

    def week(self, now: float) -> tuple[float | None, float | None, float | None]:
        """(the whole week's percent used, its reset time, the Fable week's percent used), the one reading both the
        Fable gate and a step-0 pick's fast row route on: /usage, read again once SCREEN_KEEP seconds old, which counts use
        by any session or tool; else the newest status line or stream reading, with no Fable figure."""
        if now - self.screen[0] >= SCREEN_KEEP:
            self.screen = (now, usage.screen_reading(now))
        screen = self.screen[1]
        used, resets_at = screen.get("seven_day") or week_reading(recent_streams(self.work))
        return used, resets_at, screen.get("fable_week", (None, None))[0]

    def route(self, role: str, needs: dict, request: dict, tool: str = "claude-code") -> dict:
        """The pair for role with needs and request among tool's rows, as pd.cli.select_models route prints it."""
        rows = offered_rows(os.path.join(self.plan_dir, "models-available.json"), self.table, tool)
        return pair_for(rows, role, needs, request, self.week(Clock().now())[:2])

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

    def _planning(self) -> bool:
        return os.path.realpath(self.phase_dir) == os.path.realpath(self.plan_dir)

    def _where(self) -> dict:
        """The plan and phase a Fable call is charged to: plans are told apart by the plan folder's absolute path; a
        planning Routing's phase is the plan folder's name."""
        return {"plan": os.path.realpath(self.plan_dir), "phase": os.path.basename(os.path.realpath(self.phase_dir))}


def prompt_tokens(inputs: str) -> int:
    """The estimated tokens of a stage builder's prompt: the builder's directions and inputs."""
    with open(STAGE_BUILDER, encoding="utf-8") as f:
        return len(f.read() + inputs) // 4


def stage_load(stage: dict, git: Git, base: str, inputs: str, found=None) -> dict:
    """{dims, needs}: the load of a build of the stage file's brief from base with the prompt inputs, or of a fix of
    the found findings, whose change lines come from them."""
    dims = dimensions(stage["brief"], git, base, by_driver(stage))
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


def load_available(path: str) -> dict:
    """The models-available.json in path as {'tools': [entry, ...]}, a file in the one-entry shape read as one entry;
    ValueError when the list is empty or an entry lacks 'tool' or a non-empty 'models' list."""
    try:
        available = load_json(path)
        entries = available.get("tools", [available]) if isinstance(available, dict) else []
        if not entries or not all(isinstance(e, dict) and e.get("models") and e.get("tool") for e in entries):
            raise ValueError("needs a non-empty 'tools' list, each entry with 'tool' and a non-empty 'models' list")
    except ValueError as error:
        raise ValueError(f"bad available file: {error}") from error
    return {"tools": entries}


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


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def efforts_of(entry: dict) -> set[str]:
    return {re.sub(r"[^a-z0-9]+", "", e.lower()) if e else DEFAULT_EFFORT
            for e in entry.get("efforts", [])} | {DEFAULT_EFFORT}


def load_models(path: str) -> dict:
    """The models.json table in path; ValueError naming the file and the first missing key."""
    table = load_json(path)
    rows = table.get("candidates", []) if isinstance(table, dict) else []
    missing = [k for k in MODELS_KEYS if not isinstance(table, dict) or k not in table]
    for i, row in enumerate(rows):
        keys = (*MODEL_ROW_KEYS, *TOOL_ROW_KEYS.get(row.get("tool"), ()))
        missing += [f"candidates[{i}].{k}" for k in keys if k not in row]
    if missing:
        raise ValueError(f"{path}: the models table has no key {missing[0]}")
    return table


def offered_rows(available_path: str, table_path: str, tool: str = "claude-code") -> list[dict]:
    """The table rows tool's entry offers, each with the tool's model name as tool_model."""
    available = next((e for e in load_available(available_path)["tools"] if e["tool"] == tool), None)
    if available is None:
        raise ValueError(f"{available_path}: no entry for tool {tool}")
    rows = []
    for row in (r for r in load_models(table_path)["candidates"] if r["tool"] == tool):
        entry = next((e for e in available["models"] if names_row(e, row)), None)
        if entry and row["effort"] not in EFFORT_LETTERS:
            raise ValueError(f"{table_path}: row {row['model']} {row['effort']}: effort must be low, medium or high")
        rows += [{**row, "tool_model": entry["id"]}] if entry else []
    kept = session_rows(available, rows)
    if all(r["premium"] for r in kept):
        raise ValueError(f"{available_path}: the session offers no standard model of {table_path}; premium-only"
                         " sessions are not supported, so use a standard session model")
    return kept


def names_row(entry: dict, row: dict) -> bool:
    """Whether the tool's entry names the row's model, by its match or else its id, at an effort it lists."""
    name, model = normalize(entry.get("match") or entry["id"]), normalize(row["model"])
    return (name == model or model in name.split("-")) and row["effort"] in efforts_of(entry)


def week_reading(streams: list[str]) -> tuple[float | None, float | None]:
    """The weekly used percent and reset time of the newest usage reading, (None, None) when there is none."""
    reading = usage.newest(streams)
    return reading[1].get("seven_day", (None, None)) if reading else (None, None)


def fingerprint(table: dict) -> str:
    """The sha256 of the table's candidates."""
    return hashlib.sha256(json.dumps(table["candidates"], sort_keys=True).encode()).hexdigest()


def pair_for(rows: list[dict], role: str, needs: dict | None, asked: dict,
             week: tuple[float | None, float | None]) -> dict:
    """The pair of the row choose picks for role, needs and asked, a step-0 pick fast while the week (percent used, reset
    time) has room."""
    used, resets_at = week
    pick, why = choose(rows, role, needs, asked, tier0_fast(used, resets_at, Clock().now()))
    return routed(pick, why, asked)


def routed(pick: dict, why: str, asked: dict) -> dict:
    """The pair route prints: the pick with its needs and its token and dollar caps."""
    role = asked["role"]
    # prepare and revise keep the review's caps they had on the review pick
    review_cap = rules.CAP_TOKENS["review"]
    cap_tokens = rules.build_cap(asked) if role == "build" else rules.CAP_TOKENS.get(role, review_cap)
    cap_usd = max(rules.MIN_CAP_USD, round(cap_tokens * pick["price_in"] / 1000000, 2))
    return {"name": f"{pick['model']} {pick['effort']}", "tool": pick["tool"],
            "model": pick["tool_model"], "effort": pick["effort"],
            "step": pick["step"], "premium": pick["premium"], "levels": pick["ratings"],
            "needs": PASS_NEEDS if role == "pass" else asked["needs"], "cap_tokens": cap_tokens,
            "cap_usd": min(cap_usd, asked["premium_cap_usd"]) if pick["premium"] else cap_usd,
            "price_in": pick["price_in"], "price_out": pick["price_out"],
            **{k: pick[k] for k in TOOL_ROW_KEYS.get(pick["tool"], ())}, "why": f"role {role}; {why}"}
