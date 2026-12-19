"""Command line: cronproof next|prev|explain|check (SPEC C1-C5)."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

from . import Cron, CronError, __version__
from ._check import check
from ._explain import explain
from ._zone import GAP, OVERLAP, classify, to_aware, zone_name

MAX_N = 1000  # C3
_TIME = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})[T ]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]{1,6}))?)?"
    r"(Z|z|[+-][0-9]{2}:[0-9]{2})?")


class UsageError(Exception):
    """Bad input on the command line: exit code 2."""


class _Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse would exit by itself; route it through main() so the exit code is ours
        raise UsageError(f"{message}\n{self.format_usage().rstrip()}")


def _parse_time(text: str, tz) -> datetime:
    """C2: an ISO time with an offset is used as is; without one it is read in --tz and must be unambiguous."""
    if text == "now":
        return datetime.now(timezone.utc)
    m = _TIME.fullmatch(text.strip())
    if not m:
        raise UsageError(f"--from must look like 2027-03-14T02:30, 2027-03-14T02:30:00+01:00 or now, not {text!r}")
    y, mo, d, h, mi, s, frac, off = m.groups()
    try:
        wall = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s or 0), int((frac or "0").ljust(6, "0")))
    except ValueError as e:
        raise UsageError(f"--from {text!r} is not a real time: {e}") from None
    if off:
        if off in ("Z", "z"):
            delta = timedelta(0)
        else:
            sign = -1 if off[0] == "-" else 1
            hh, mm = int(off[1:3]), int(off[4:])  # off is +HH:MM
            if hh > 23 or mm > 59:
                raise UsageError(f"--from offset {off} is out of range")
            delta = sign * timedelta(hours=hh, minutes=mm)
        return wall.replace(tzinfo=timezone(delta))
    try:
        kind, instants = classify(wall, tz)  # seconds count: Liberia's 1972 gap ended at 00:44:30
    except OverflowError:
        raise UsageError(f"--from {text!r} is outside the supported years") from None
    if kind == GAP:
        raise UsageError(f"--from {text} does not exist in {zone_name(tz)} (the clocks skip it); "
                         "add an offset to say which instant you mean")
    if kind == OVERLAP:
        a, b = (to_aware(i, tz).strftime("%z") for i in instants)
        raise UsageError(f"--from {text} happens twice in {zone_name(tz)}; add an offset: "
                         f"{a[:3]}:{a[3:]} (first) or {b[:3]}:{b[3:]} (second)")
    return wall.replace(tzinfo=tz)


def _count(text: str) -> int:
    if not re.fullmatch(r"[0-9]{1,7}", text):
        raise argparse.ArgumentTypeError(f"must be a whole number 1-{MAX_N}, not {text!r}")
    n = int(text)
    if not 1 <= n <= MAX_N:
        raise argparse.ArgumentTypeError(f"must be between 1 and {MAX_N}, not {n}")
    return n


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(prog="cronproof", description="Cron schedules that stay right across DST changes.")
    p.add_argument("--version", action="version", version=f"cronproof {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)  # subcommand parsers are _Parser too: argparse uses type(p)

    def common(sp):
        sp.add_argument("expression", help='cron expression in quotes, e.g. "30 2 * * *"')
        sp.add_argument("--tz", help="IANA time zone, e.g. Europe/London (default UTC)")  # None is UTC

    for name, helptext in (("next", "next run times"), ("prev", "previous run times")):
        sp = sub.add_parser(name, help=helptext)
        common(sp)
        sp.add_argument("--from", dest="start", default="now", help="start time (ISO 8601, default now)")
        sp.add_argument("-n", type=_count, default=5, help=f"how many (1-{MAX_N}, default 5)")
        sp.add_argument("--gap", choices=("shift", "skip"), default="shift")
        sp.add_argument("--overlap", choices=("first", "all"), default="first")
        sp.add_argument("--json", action="store_true", help="print a JSON array (an answer object with --certify)")
        sp.add_argument("--certify", action="store_true",
                        help="check the answer with the independent checker (SPEC V); exit 3 if it is refused")
    sp = sub.add_parser("explain", help="say in English what the schedule does")
    sp.add_argument("expression")
    sp = sub.add_parser("check", help="warn about surprising behaviour, including DST")
    common(sp)
    sp.add_argument("--from", dest="start", default="now", help="look at DST changes from here (default now)")
    sp.add_argument("--gap", choices=("shift", "skip"), default="shift")
    sp.add_argument("--overlap", choices=("first", "all"), default="first")
    sp.add_argument("--json", action="store_true")
    return p


def run(argv) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "explain":
        cron = Cron(args.expression)
        print(explain(cron.fields))
        print(f"canonical: {cron}")
        if not cron.can_fire:
            print("note: no date ever matches, so this schedule never runs")
        return 0
    cron = Cron(args.expression, tz=args.tz, gap=args.gap, overlap=args.overlap)
    start = _parse_time(args.start, cron.tz)
    if args.cmd == "check":
        findings = check(cron, start)
        if args.json:
            print(json.dumps([f.__dict__ for f in findings], indent=2))
        elif not findings:
            print("ok: no surprises found")
        for f in findings if not args.json else ():
            print(f"{f.level}: {f.message}")
        return 1 if any(f.level == "error" for f in findings) else 0
    times = cron.take(start, args.n, reverse=args.cmd == "prev")
    if args.certify:
        return _certified(args, cron, start, times)
    if args.json:
        print(json.dumps([t.isoformat() for t in times]))
    else:
        for t in times:
            print(t.isoformat())
        if not times:
            print("no run times" + ("" if cron.can_fire else ": this schedule can never run"), file=sys.stderr)
    return 0


def _certified(args, cron, start, times) -> int:
    """V5: hand the answer to cronproof.certify, which shares no code with the engine, and report its verdict."""
    from .certify import Refused, from_json

    answer = {"expression": args.expression, "tz": zone_name(cron.tz), "gap": args.gap, "overlap": args.overlap,
              "direction": args.cmd, "from": start.isoformat(), "n": args.n, "runs": [t.isoformat() for t in times]}
    if args.json:
        print(json.dumps(answer, indent=2))
    else:
        for t in times:
            print(t.isoformat())
    try:
        cert = from_json(answer)
    except Refused as e:  # pragma: no cover - reaching this means the engine is wrong; tests plant bugs to get here
        print(f"cronproof: REFUSED by the independent checker: {e}", file=sys.stderr)
        return 3
    if cert.runs:
        runs = f"{cert.runs} run" + ("s" if cert.runs > 1 else "")
        print(f"certified: {runs}; every matching minute of {cert.days_checked} days checked independently",
              file=sys.stderr)
    else:
        print("certified: no runs, and the independent checker finds none in years 1-9999", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    """Run the command line; argv=None reads sys.argv, as argparse does."""
    try:
        code = run(argv)
        sys.stdout.flush()
        return code
    except CronError as e:
        print(f"cronproof: error: {e}", file=sys.stderr)
        caret = e.caret()
        if caret:
            print(caret, file=sys.stderr)
        return 2
    except (UsageError, ValueError, TypeError) as e:
        print(f"cronproof: error: {e}", file=sys.stderr)
        return 2
    except BrokenPipeError:  # `cronproof next ... -n 1000 | head -1`: stop quietly, like other Unix tools
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        return 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
