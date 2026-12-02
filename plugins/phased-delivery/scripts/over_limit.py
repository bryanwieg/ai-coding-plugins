"""The over-limit report of a stage's edit files before the stage, and the check of its allow citations.

The limits are the measurer's merged with load_settings' for the repository and the plan directory.
"""

import importlib.util
import itertools
import os

_sections_spec = importlib.util.spec_from_file_location(
    "pack_sections", os.path.join(os.path.dirname(__file__), "pack_sections.py"))
pack_sections = importlib.util.module_from_spec(_sections_spec)
_sections_spec.loader.exec_module(pack_sections)
measure = pack_sections.measure


def plan_limits(repo, plan_dir, r):
    """The measurer's limits merged with the settings'; the measurer's alone, after an error row, when invalid."""
    try:
        return {**measure.LIMITS, **measure.practice_settings.load_settings(repo, plan_dir)["limits"]}
    except ValueError as e:
        r.add(os.path.relpath(str(e).split(": ")[0], repo), "-", "settings", str(e))
        return measure.LIMITS


def add_problems(sid, s, repo, r):
    """Adds to r an over-limit warning per value of the stage's edit files past s["limits"] that the brief's allow
    does not cover, and a cite error per allow entry whose citation is not found."""
    brief = s["brief"]
    allow = brief.get("allow", [])
    over = [f for f in over_limits(repo, edit_paths(repo, brief), s["limits"]) if not measure.allowed(f, allow)]
    rows = [(f"{sid}/files", "over-limit",
             f"{f['file']}{':' + f['name'] if f['name'] else ''} {f['metric']} {f['value']}/{f['limit']} "
             "before the stage") for f in over] + \
        [(f"{sid}/allow/{i}", "cite", f"{a['cites']['where']} (shows {a['cites']['shows']!r}) is not found")
         for i, a in enumerate(allow) if not cited(repo, a["cites"])]
    for where, kind, msg in rows:
        r.add(s["file"], where, kind, msg)


def edit_paths(repo, brief):
    return sorted({f["path"] for f in brief["files"] if f["action"] == "edit" and not measure.is_test(f["path"])
                   and os.path.isfile(os.path.join(repo, f["path"]))})


def over_limits(repo, paths, limits):
    """{file, name, metric, value, limit} of each value of the paths' files and functions past its limit."""
    python, _ = measure.python_parsed([p for p in paths if p.endswith(".py")],
                                      lambda p: measure.read_text(os.path.join(repo, p)))
    texts = {p: pack_sections.read(repo, p) for p in paths if p.endswith(".go")}
    go, _ = measure.go_counts.counts({p: t for p, t in texts.items() if t})
    values = itertools.chain.from_iterable(file_values(p, c) for p, c in {**python, **go}.items())
    return [{**v, "limit": limits[v["metric"]]} for v in values if v["value"] > limits[v["metric"]]]


def file_values(path, counts):
    functions = [{"file": path, "name": q, "metric": m, "value": f[m]}
                 for (q, f), m in itertools.product(counts["functions"].items(), measure.METRICS)]
    return [{"file": path, "name": "", "metric": "file_lines", "value": counts["lines"]}] + functions


def cited(repo, cites):
    # base HEAD: only the citation as the file is now matters; outside a git repository excerpt reads it alone
    return bool(measure.plan_check.WHERE.fullmatch(cites["where"].strip().strip("`"))) \
        and measure.plan_check.excerpt(repo, "HEAD", cites["where"], cites["shows"]) is not None
