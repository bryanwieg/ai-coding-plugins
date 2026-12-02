#!/usr/bin/env python3
"""Write frontiercode.json from Cognition's FrontierCode page.

Usage:
  fetch-frontiercode.py OUT_DIR                (fetches the page)
  fetch-frontiercode.py OUT_DIR --input PAGE   (offline, a saved copy)

Reads the per-model, per-level results embedded in the page's
`self.__next_f` payload: one row per model and thinking level with the
score, cost per rollout and output tokens of the `main` subset.
Exits 2 without writing anything if the fetch fails or the page format
changed.
"""

import argparse
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.request

PAGE_URL = "https://cognition.com/frontiercode"
PUSH = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
DATA_KEY = '"data":'
FIELDS = {"score": "new_score", "cost_usd": "cost", "output_tokens": "tokens"}


class PageError(Exception):
    pass


def fetch_page():
    request = urllib.request.Request(PAGE_URL, headers={"User-Agent": "fetch-frontiercode"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8")


def payload(html):
    chunks = PUSH.findall(html)
    if not chunks:
        raise PageError("no self.__next_f payload in the page")
    return "".join(json.loads(chunk) for chunk in chunks)


def has_main(levels):
    return isinstance(levels, dict) and bool(levels) and all(
        isinstance(v, dict) and "main" in v for v in levels.values())


def is_level_data(value):
    """True for {model: {level: {"main": {...}}}}, the per-level results."""
    return isinstance(value, dict) and bool(value) and all(has_main(m) for m in value.values())


def level_data(text):
    decoder = json.JSONDecoder()
    for match in re.finditer(re.escape(DATA_KEY), text):
        try:
            value, _ = decoder.raw_decode(text, match.end())
        except json.JSONDecodeError:
            continue
        if is_level_data(value):
            return value
    raise PageError("no per-level objects (data: {model: {level: {main: ...}}}) in the payload")


def checked_value(model, effort, field, value):
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    valid = is_number and (0 <= value <= 1 if field == "score" else value > 0)
    if not valid:
        rule = "a number in 0..1" if field == "score" else "a positive number"
        raise PageError(f"{model} {effort}: {field} is {value!r}, not {rule}")
    return value


def row(model, effort, main):
    missing = [key for key in FIELDS.values() if key not in main]
    if missing:
        raise PageError(f"{model} {effort}: main has no {', '.join(missing)}")
    values = {field: checked_value(model, effort, field, main[key]) for field, key in FIELDS.items()}
    return {"model": model, "effort": effort.lower(), **values}


def rows_from(data):
    return [
        row(model, effort, result["main"])
        for model, levels in data.items()
        for effort, result in levels.items()
    ]


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out_dir")
    parser.add_argument("--input", help="a saved copy of the page")
    return parser.parse_args(argv)


def read_page(path):
    if path is None:
        return fetch_page()
    with open(path, encoding="utf-8") as saved:
        return saved.read()


def main(argv):
    args = parse_args(argv)
    try:
        rows = rows_from(level_data(payload(read_page(args.input))))
    except (OSError, urllib.error.URLError, PageError, json.JSONDecodeError) as e:
        print(f"fetch-frontiercode: {e}", file=sys.stderr)
        return 2
    table = {
        "checked": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
        "source": PAGE_URL,
        "rows": rows,
    }
    out_path = os.path.join(args.out_dir, "frontiercode.json")
    with open(out_path, "w") as out:
        json.dump(table, out, indent=2)
        out.write("\n")
    print(f"wrote {len(rows)} rows to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
