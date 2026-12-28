"""Judge a repository's existing tests and delete the whole tests that fail the value rules.

Usage:
  python3 -m pd.cli.curate_tests --repo DIR --available PATH [-- PATH ...]

Judges the tracked test files of DIR, and each PATH, a tracked file relative to DIR that the project's suite or CI
runs as a test under a name that does not show it. PATH of --available is models-available.json, the models each tool
offers. Prints the tests removed, the files not judged and the removals refused, each with its reason, and where the
records of the calls are. The files are judged as HEAD has them; one that differs in the working tree is left as it is.
Deletes in DIR's working tree only: it makes no branch or commit and runs no test.

Exit codes: 0 the run completed, also when no tool could judge; 2 invalid input or a failed run, with DIR unchanged.
"""

import argparse
import os
import sys

from pd.effects.system import Git, Runner
from pd.services.curate_tests import Curation, Noted, curate
from pd.services.models import MODELS_TABLE, load_available
from pd.services.run_context import Halt


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", required=True)
    p.add_argument("--available", required=True)
    p.add_argument("paths", nargs="*", metavar="PATH")
    a = p.parse_args(argv)
    try:
        load_available(a.available)
    except (ValueError, TypeError, AttributeError) as error:
        p.error(f"--available {a.available}: {error}")
    return a


def _section(title: str, noted: list[Noted]) -> str:
    # a judge's reason may hold line breaks
    lines = [f"- `{n.name}`: {' '.join(n.why.split())}" for n in noted]
    return f"## {title}\n\n" + ("\n".join(lines) or "none")


def _report(curation: Curation) -> str:
    return "\n\n".join(["# Test curation", _section("Removed", curation.removed),
                        _section("Removals refused", curation.refused), _section("Not judged", curation.not_judged),
                        f"Call records: {curation.records}"])


def main(argv: list[str]) -> int:
    a = parse_args(argv)
    try:
        found = Git(a.repo, Runner()).toplevel()
        if found is None:
            raise ValueError(f"--repo {a.repo} is not in a git repository")
        curation = curate(os.path.realpath(found), a.paths, (a.available, MODELS_TABLE))
    except (Halt, OSError, RuntimeError, ValueError) as error:
        print(f"{os.path.basename(sys.argv[0])}: {error}", file=sys.stderr)
        return 2
    print(_report(curation))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
