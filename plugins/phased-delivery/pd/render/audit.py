"""The audit report audit.py prints."""

import itertools
import json

# the report's ## section titles, in order; the audit-practice skill names them
SECTIONS = ("Hotspots", "Findings", "Not measured", "Helper candidates")


def finding_line(f: dict) -> str:
    site = f"line {f['line']} {f['name']}".rstrip()
    detail = f" ({f['detail']})" if f["detail"] else ""
    return f"- {f['level']} {f['kind']} {site}: {f['metric']} {f['value']}/{f['limit']}{detail}"


def _spot_entry(number: int, spot: dict, lines: list[str]) -> str:
    """One ranked hotspot with its findings and review lines indented under it."""
    under = [*map(finding_line, spot["findings"]), *lines]
    return (f"{number}. `{spot['file']}:{spot['line']}` {spot['name'] or '(file)'} score {spot['score']}\n"
            + "\n".join("   " + line for line in under))


def _file_entry(file: str, found) -> str:
    return f"### {file}\n\n" + "\n".join(map(finding_line, found))


def _candidate_entry(candidate: dict) -> str:
    return (f"### {candidate['module']}\n\n- imported by: {', '.join(candidate['importers'])}\n"
            f"- draft: {json.dumps(candidate['draft'])}")


def audit_report(result: dict, count: int) -> str:
    """The Markdown report of result: its first count hotspots with their review lines, every finding by file, then
    what was not measured, then the helper candidates."""
    ranked = itertools.zip_longest(result["hotspots"][:count], result["reviews"], fillvalue=[])
    spots = [_spot_entry(i, spot, lines) for i, (spot, lines) in enumerate(ranked, 1)]
    by_file = itertools.groupby(sorted(result["findings"], key=lambda f: (f["file"], f["line"])), lambda f: f["file"])
    files = [_file_entry(file, found) for file, found in by_file]
    missing = [f"- {p}" for p in result["not_measured"]]
    helpers = [_candidate_entry(c) for c in result["candidates"]]
    return "\n\n".join(["# Audit", f"## {SECTIONS[0]}", "\n".join(spots) or "none", f"## {SECTIONS[1]}",
                        *(files or ["none"]), f"## {SECTIONS[2]}", "\n".join(missing) or "none",
                        f"## {SECTIONS[3]}", *(helpers or ["none"])]) + "\n"
