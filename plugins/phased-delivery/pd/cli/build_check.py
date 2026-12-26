"""Gate, record and commit the stages of a phase for implement-in-phases.

Usage:
  python3 -m pd.cli.build_check start PHASE_DIR [--repo DIR]
  python3 -m pd.cli.build_check can-try PHASE_DIR STAGE MODEL EFFORT
  python3 -m pd.cli.build_check record PHASE_DIR STAGE|review|prepare|revise --tool claude-code|codex --model M
                                --effort E --exit N --tokens X --cost Y [--cap USD]
                                [--tool-calls N] [--premium] [--fix [--fix-test PATH]...] [--started ISO8601]
                                [--seconds N] [--reuse FILE] [--before TREE]
                                [--role builder|fixer] [--repo DIR]
  python3 -m pd.cli.build_check checks PHASE_DIR STAGE [--repo DIR]
  python3 -m pd.cli.build_check reject PHASE_DIR STAGE WHY
  python3 -m pd.cli.build_check commit PHASE_DIR STAGE [--subject-suffix TEXT]
                                [--extra-trailer LINE]... [--repo DIR]
  python3 -m pd.cli.build_check spend PHASE_DIR
  python3 -m pd.cli.build_check finish PHASE_DIR [--stopped] [--extra-trailer LINE]...
                                [--repo DIR]

PHASE_DIR is a plan's phase folder NN-name: phase.json, one stage file
NN.n.json per stage (phase.schema.json and stage.schema.json in
skills/plan-in-phases) and review.json (written by the phase reviewer,
review.schema.json in skills/implement-in-phases). The script reads the
briefs and writes only the records: the start state, prepare, review and revise runs
and the built commit in phase.json, and each stage's revisions, attempts and
commit in its stage file. Status is never edited: phase.md and plan.md are
re-rendered from the records. --repo defaults to the current directory.

start     validates phase.json and the stage files and writes HEAD and the
          paths already modified into phase.json's record. On resume (HEAD
          already set) it adds the paths modified since, other than stage
          files and the plan's, so the driver never restores them. Exit 5
          when the only problem is a brief changed without a higher
          revision; exit 1 on other invalid JSON or, on the first start, a
          stage's file already modified. When a stage is not done, it also
          removes built from phase.json's record and re-renders the plan.
can-try   exit 1 when the pair is used up at the brief's current revision: by
          three failed or rejected attempts, or one accepted or stopped; an
          error or blocked attempt does not count.
record    logs an attempt and gates a build: no uncommitted path outside the
          scope rule, every check command of the stage passes and pd.measure
          finds nothing high in the stage's change (why "measured"; the
          attempt holds the findings as measured). Prints one JSON line
          {stage, attempt, result, why, outside, checks, measured}. Exit 0
          accepted; 1 failed; 3 budget stop (build exit 8); 4 error (any
          other build exit: not a try of the pair); 6 blocked (a failed
          check broken by an earlier stage: the attempt's blamed names its
          stage and commit; not a try of the pair). Exit 2, nothing logged,
          for --model orchestrator on a stage that is not session_only.
          Stages "review", "prepare" and "revise" are logged for spend only. --live
          streams each check to stderr as it runs: "[check-<stage>-script] $ <cmd>",
          each output line (stdout and stderr merged) and
          "[check-<stage>-script] exit N". --started and --seconds (the call's start and whole
          seconds) are stored in the attempt or run, as are --beyond-pack
          and --test-runs (lines read beyond the context pack, test runs:
          whole numbers, 0 or more) and --output-tokens and --model-seconds
          (the call's output tokens and API seconds); an attempt whose
          checks ran also gets check_started and check_seconds, and each
          printed checks entry its seconds. --reuse FILE names a checks.json
          of the checks command: when its stage and commands are the
          brief's, every exit is 0 and its fingerprint is the tree's now,
          its checks are recorded instead of a run, with checks_reused
          true and check_seconds 0 (--live prints "[check-<stage>-script] reused
          $ <cmd>" for each). --before TREE names the tree before the call, by
          default HEAD with the preexisting paths as they stand; --role says who
          made the change, by default fixer with --fix and builder otherwise.
checks    runs the stage's checks like record --live, printing each command,
          its output and exit, then pd.measure's findings and unmeasured
          paths ("[measure-<stage>-script] ..."), then each new Python function
          that resembles an existing one, with both places and the score, and
          each changed code file not compared ("[similar-<stage>-script] ...",
          which never changes the exit); exit 0 when all pass and no
          finding is high, 1 otherwise. When
          CLAUDE_BUILD_COMMANDS is set it writes checks.json beside that
          folder: the stage, the checks, the started time and the tree's
          fingerprint (a hash of HEAD and each uncommitted path outside the
          plan folder, caches left out, with its content hash or absent).
reject    marks the stage's accepted, uncommitted attempt rejected.
commit    commits the stage's changed files with the stage trailers (an
          empty commit for a session-only or reopened stage with none),
          writes the commit into the stage's record and re-renders.
spend     prints the premium spend: costs of --premium attempts (cap when
          the cost is unknown), as a bare number.
finish    refuses while a stage has no commit or is reopened, validates the
          review, sets the record's built commit, re-renders and commits the
          plan directory with a Phase: trailer. --stopped only commits.

can-try and record store the hash of the stage's brief under its revision;
every subcommand but start exits 5, nothing changed, when a brief changed
since its revision was stored or the revision is lower than a stored one:
raise the revision. Every subcommand validates phase.json and the stage
files as start does; but for start, another problem is exit 2, one JSON
line each.
record exits 2, nothing logged, for a stage with a commit without --fix,
and for --fix-test without --fix. --fix-test PATH, repeated: a test path
outside the brief the fix may change; changed, it is in the attempt's
tests_outside, not outside, and commit takes it.

Exit codes not listed: 0 done; 1 refused (one JSON line per problem for
invalid JSON); 2 bad usage, a missing file, or start has not run."""

import argparse
import json
import sys

import pd.measure
from pd.effects.system import Git, Runner
from pd.rules.split import TOOLS
from pd.services.gate import Declined, Gate, Refused

# record's printed result as its exit; review, prepare and revise runs exit 0
EXITS = {"accepted": 0, "failed": 1, "stopped": 3, "error": 4, "blocked": 6}


def gate_of(a):
    runner = Runner()
    found = runner.run(["git", "rev-parse", "--show-toplevel"], getattr(a, "repo", "."))
    if found.code:
        raise RuntimeError(f"git rev-parse --show-toplevel: {(found.err + found.out).strip()}")
    top = found.out.strip()
    return Gate(top, a.phase_dir, Git(top, runner), runner, pd.measure)


def cmd_start(a):
    gate_of(a).start()
    return 0


def cmd_can_try(a):
    ok, why = gate_of(a).can_try(a.stage, a.model, a.effort)
    if why:
        print(why)
    return 0 if ok else 1


def cmd_record(a):
    line = gate_of(a).record(a, None)
    print(json.dumps(line))
    return EXITS.get(line["result"], 0)


def cmd_checks(a):
    return gate_of(a).checks(a.stage)


def cmd_reject(a):
    gate_of(a).reject(a.stage, a.why)
    return 0


def cmd_commit(a):
    print(gate_of(a).commit(a.stage, a.subject_suffix, a.extra_trailer))
    return 0


def cmd_spend(a):
    print(f"{gate_of(a).spend():.2f}")
    return 0


def cmd_finish(a):
    print(gate_of(a).finish(a.stopped, a.extra_trailer))
    return 0


def number(text):
    if text == "unknown":
        return None
    try:
        return float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number or 'unknown': {text}")


def whole(text):
    if not text.isdigit():
        raise argparse.ArgumentTypeError(f"not a whole number 0 or more: {text}")
    return int(text)


def record_options(sub, staged):
    s = sub.add_parser("record", parents=[staged])
    s.add_argument("--tool", required=True, choices=TOOLS)
    for k in ("--model", "--effort"):
        s.add_argument(k, required=True)
    s.add_argument("--exit", type=int, required=True, dest="exit_code")
    for k in ("--tokens", "--cost", "--cap", "--tool-calls"):
        s.add_argument(k, type=number, required=k in ("--tokens", "--cost"))
    for k in ("--premium", "--fix", "--live"):
        s.add_argument(k, action="store_true")
    s.add_argument("--fix-test", action="append", default=[], dest="fix_tests", metavar="PATH")
    s.add_argument("--seconds", type=int)
    for k in ("--beyond-pack", "--test-runs", "--output-tokens", "--model-seconds"):
        s.add_argument(k, type=whole)
    for k in ("--started", "--reuse", "--feedback"):
        s.add_argument(k)
    s.add_argument("--before", metavar="TREE", help="the tree before the call")
    s.add_argument("--role", choices=("builder", "fixer"), help="who made the change")
    s.add_argument("--routed", type=json.loads, help="the needs and dimensions the attempt was routed with")
    s.add_argument("--split", type=json.loads, help="the split that picked the attempt's tool: {tool, figures, "
                   "override, kept, unavailable}, and tie when the final tie rule decided")
    s.add_argument("--session", type=json.loads, help="the attempt's session: {id, mode, from, folder}")
    s.add_argument("--why", help="review, prepare and revise only: the run's outcome")


def other_options(sub, phased, staged):
    sub.add_parser("checks", parents=[staged])
    s = sub.add_parser("reject")
    for k in ("phase_dir", "stage", "why"):
        s.add_argument(k)
    s = sub.add_parser("commit", parents=[staged])
    s.add_argument("--subject-suffix", default="")
    s.add_argument("--extra-trailer", action="append", default=[])
    s = sub.add_parser("spend")
    s.add_argument("phase_dir")
    s = sub.add_parser("finish", parents=[phased])
    s.add_argument("--stopped", action="store_true")
    s.add_argument("--extra-trailer", action="append", default=[])


def parse_args(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    phased = argparse.ArgumentParser(add_help=False)
    phased.add_argument("phase_dir")
    phased.add_argument("--repo", default=".")
    staged = argparse.ArgumentParser(add_help=False, parents=[phased])
    staged.add_argument("stage")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("start", parents=[phased])
    s = sub.add_parser("can-try")
    for k in ("phase_dir", "stage", "model", "effort"):
        s.add_argument(k)
    record_options(sub, staged)
    other_options(sub, phased, staged)
    a = p.parse_args(argv)
    if a.cmd == "record" and a.role is None:
        a.role = "fixer" if a.fix else "builder"
    return a


COMMANDS = {"start": cmd_start, "can-try": cmd_can_try, "record": cmd_record, "checks": cmd_checks,
            "reject": cmd_reject, "commit": cmd_commit, "spend": cmd_spend, "finish": cmd_finish}


def main(argv):
    a = parse_args(argv)
    if getattr(a, "fix_tests", []) and not a.fix:
        print("--fix-test is valid only with --fix", file=sys.stderr)
        return 2
    try:
        return COMMANDS[a.cmd](a)
    except Refused as e:
        print(e)
        return e.code
    except Declined as e:
        print(e, file=sys.stderr)
        return e.code
    except (OSError, RuntimeError, ValueError) as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
