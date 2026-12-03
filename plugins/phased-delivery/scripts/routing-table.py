#!/usr/bin/env python3
"""Write routing-table.json from the AA report and frontiercode.json.

Usage:
  routing-table.py AA_REPORT FRONTIERCODE OUT_DIR

Joins the sources by base model name and thinking level, keeping low,
medium and high, and writes per candidate its levels, ranks, relative cost
and time and list prices; no source score, cost or token count is written.
Writes only when the fingerprint changed.
Exits 0 written, 1 unchanged, 2 bad input (nothing written).
"""

import hashlib
import json
import os
import sys

TABLE_FILE = "routing-table.json"
EFFORTS = ("low", "medium", "high")  # thinking is capped at high
# Each floor is a reference candidate's ratio to the best, rounded down.
FLOORS = {"coding": [0.41, 0.67, 0.78], "intelligence": [0.48, 0.78, 0.83]}
# A candidate is premium when its output price is at least this many dollars
# per million tokens.
PREMIUM_PRICE_OUT = 30
AA_KEYS = ("creator", "model", "effort", "name", "released", "intelligence_index",
           "price_in_per_1m_usd", "price_out_per_1m_usd", "output_tokens_per_second")
FC_KEYS = ("model", "effort", "score", "cost_usd", "output_tokens")


class BadSource(Exception):
    pass


def load_source(path, doc_keys, row_keys):
    try:
        with open(path) as source:
            doc = json.load(source)
    except (OSError, json.JSONDecodeError) as e:
        raise BadSource(f"{path}: {e}")
    if not isinstance(doc, dict) or not isinstance(doc.get("rows"), list) or not doc["rows"]:
        raise BadSource(f"{path}: no rows")
    missing = [k for k in doc_keys if k not in doc]
    if missing:
        raise BadSource(f"{path}: no key {missing[0]}")
    for i, row in enumerate(doc["rows"]):
        missing_in_row = [k for k in row_keys if not isinstance(row, dict) or k not in row]
        if missing_in_row:
            raise BadSource(f"{path}: rows[{i}] has no key {missing_in_row[0]}")
    return doc


def key_of(row):
    return row["model"], (row["effort"] or "").lower()


def identity(key, aa, model_row):
    model, effort = key
    base = aa or model_row
    return {"creator": base["creator"], "model": model, "effort": effort,
            "name": aa["name"] if aa else f"{model} ({effort})",
            "released": base["released"],
            "premium": base["price_out_per_1m_usd"] is not None
            and base["price_out_per_1m_usd"] >= PREMIUM_PRICE_OUT,
            "price_in": base["price_in_per_1m_usd"], "price_out": base["price_out_per_1m_usd"]}


def raw_values(aa, fc):
    aa, fc = aa or {}, fc or {}
    tokens, speed = fc.get("output_tokens"), aa.get("output_tokens_per_second")
    return {"coding": fc.get("score"), "intelligence": aa.get("intelligence_index"),
            "cost": fc.get("cost_usd"),
            "time": tokens / speed if tokens is not None and speed else None}


def joined(aa_rows, fc_rows):
    """(identity, raw values) per kept candidate; models AA does not list are left out."""
    aa = {key_of(r): r for r in aa_rows}
    fc = {key_of(r): r for r in fc_rows}
    models = {r["model"]: r for r in aa_rows}
    keys = sorted((k for k in aa.keys() | fc.keys() if k[1] in EFFORTS and k[0] in models),
                  key=lambda k: (k[0], EFFORTS.index(k[1])))
    return [(identity(k, aa.get(k), models[k[0]]), raw_values(aa.get(k), fc.get(k))) for k in keys]


def level(value, best, floors):
    if value is None or not best:
        return None
    return sum(value / best >= f for f in floors) - 1


def rank(value, values):
    if value is None:
        return None
    return 1 + sum(v is not None and v > value for v in values)


def relative(value, values):
    known = [v for v in values if v]
    if value is None or not known:
        return None
    return float(f"{value / min(known):.2g}")


def candidate(ident, raw, columns, best):
    return {**ident,
            "levels": {p: level(raw[p], best[p], FLOORS[p]) for p in FLOORS},
            "ranks": {p: rank(raw[p], columns[p]) for p in FLOORS},
            "cost_rel": relative(raw["cost"], columns["cost"]),
            "time_rel": relative(raw["time"], columns["time"])}


def candidates_of(aa_rows, fc_rows):
    entries = joined(aa_rows, fc_rows)
    columns = {p: [raw[p] for _, raw in entries] for p in ("coding", "intelligence", "cost", "time")}
    best = {p: max((v for v in columns[p] if v is not None), default=None) for p in FLOORS}
    return [candidate(ident, raw, columns, best) for ident, raw in entries]


def fingerprint(candidates):
    text = json.dumps({"floors": FLOORS, "candidates": candidates}, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def written_fingerprint(path):
    try:
        with open(path) as table:
            return json.load(table).get("fingerprint")
    except FileNotFoundError:
        return None


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    aa_path, fc_path, out_dir = argv
    try:
        aa_doc = load_source(aa_path, ("checked", "attribution"), AA_KEYS)
        fc_doc = load_source(fc_path, ("checked", "source"), FC_KEYS)
    except BadSource as e:
        print(f"routing-table: {e}", file=sys.stderr)
        return 2
    candidates = candidates_of(aa_doc["rows"], fc_doc["rows"])
    new_fingerprint = fingerprint(candidates)
    path = os.path.join(out_dir, TABLE_FILE)
    if written_fingerprint(path) == new_fingerprint:
        print(f"{new_fingerprint} unchanged")
        return 1
    table = {"format": 1, "fingerprint": new_fingerprint,
             "checked": min(aa_doc["checked"], fc_doc["checked"]),
             "attribution": f"{aa_doc['attribution']}; FrontierCode: Cognition ({fc_doc['source']})",
             "floors": FLOORS, "candidates": candidates}
    with open(path, "w") as out:
        json.dump(table, out, indent=2)
        out.write("\n")
    print(f"{new_fingerprint} changed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
