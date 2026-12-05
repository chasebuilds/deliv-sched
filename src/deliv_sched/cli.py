"""Command line: schedule, check, whatif, demo."""

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .checker import check_schedule, read_schedule_csv
from .demo import write_inputs
from .loader import InputError, load_problem
from .reports import outcome_dict, summary_text, to_json, whatif_text, write_outputs
from .scheduler import schedule
from .whatif import build_scenarios, run_whatif

EXIT_OK, EXIT_VIOLATIONS, EXIT_INPUT = 0, 1, 2


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="deliv-sched",
        description="Delivery appointment and dock door scheduler (synthetic planning model).",
    )
    p.add_argument("--version", action="version", version=f"deliv-sched {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("schedule", help="build a schedule from an input directory")
    s.add_argument("--input", "-i", required=True, help="directory with the four input files")
    s.add_argument("--out", "-o", help="write CSV, JSON, text and HTML reports here")
    s.add_argument("--no-local-search", action="store_true", help="greedy pass only")
    s.add_argument("--json", action="store_true", help="print JSON instead of the text summary")

    c = sub.add_parser("check", help="validate a schedule CSV against the rules")
    c.add_argument("--input", "-i", required=True, help="directory with the four input files")
    c.add_argument("--schedule", "-s", required=True, help="CSV with po,door,start,end")
    c.add_argument("--json", action="store_true", help="print violations as JSON")

    w = sub.add_parser("whatif", help="compare the baseline with an added door or longer hours")
    w.add_argument("--input", "-i", required=True, help="directory with the four input files")
    w.add_argument("--add-door", metavar="SPEC",
                   help="e.g. type=both,palletized=yes,floor=yes,open=06:00,close=22:00")
    w.add_argument("--extend-hours", type=int, metavar="MINUTES",
                   help="push door close, last start and latest shift end out")
    w.add_argument("--out", "-o", help="write whatif.csv, whatif.txt and the reports here")
    w.add_argument("--json", action="store_true", help="print JSON instead of the table")

    d = sub.add_parser("demo", help="write the synthetic demo inputs and every output")
    d.add_argument("--out", "-o", required=True, help="output directory")
    return p


def _cmd_schedule(args) -> int:
    problem = load_problem(args.input)
    result = schedule(problem, local_search=not args.no_local_search)
    if args.out:
        write_outputs(result, args.out)
    if args.json:
        sys.stdout.write(to_json(result))
    else:
        sys.stdout.write(summary_text(result))
    return EXIT_OK


def _cmd_check(args) -> int:
    problem = load_problem(args.input)
    path = Path(args.schedule)
    if not path.is_file():
        raise InputError(f"schedule file not found: {path.name}")
    try:
        rows = read_schedule_csv(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise InputError(str(exc)) from None
    found = check_schedule(problem, rows)
    if args.json:
        sys.stdout.write(json.dumps({"rows": len(rows), "violations": [v.__dict__ for v in found]},
                                    indent=2) + "\n")
    else:
        print(f"Checked {len(rows)} appointment(s): {len(found)} violation(s)")
        for v in found:
            print(f"  {v.code:<20} {v.po or '-':<10} {v.door or '-':<6} {v.detail}")
    return EXIT_VIOLATIONS if found else EXIT_OK


def _cmd_whatif(args) -> int:
    problem = load_problem(args.input)
    scenarios = build_scenarios(problem, args.add_door, args.extend_hours)
    baseline = schedule(problem)
    outcomes = run_whatif(problem, scenarios, baseline)
    if args.out:
        write_outputs(baseline, args.out, outcomes)
    if args.json:
        sys.stdout.write(json.dumps([outcome_dict(o) for o in outcomes], indent=2) + "\n")
    else:
        sys.stdout.write(whatif_text(outcomes))
    return EXIT_OK


def _cmd_demo(args) -> int:
    out = Path(args.out)
    write_inputs(out / "inputs")
    problem = load_problem(out / "inputs")
    result = schedule(problem)
    outcomes = run_whatif(problem, build_scenarios(problem), result)
    written = write_outputs(result, out, outcomes)
    sys.stdout.write(summary_text(result))
    print(f"\nWrote inputs/ and {len(written)} report files.")
    return EXIT_OK


COMMANDS = {"schedule": _cmd_schedule, "check": _cmd_check, "whatif": _cmd_whatif,
            "demo": _cmd_demo}


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except InputError as exc:
        print(f"deliv-sched: error: {exc}", file=sys.stderr)
        return EXIT_INPUT
