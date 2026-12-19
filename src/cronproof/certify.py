"""An independent checker for cronproof's answers (SPEC V1-V5).

`certify()` is given a schedule, a start time and a list of run times, and decides on its own whether that list is
exactly right: every time is a run of the schedule, and no run between the start and the last time is missing.

It shares no code with the engine. It imports only the standard library, reads the expression with its own small
reader, and works day by day: for each calendar day in the span it asks "does this day match?" and, if so, turns
each matching wall-clock minute into instants with zoneinfo directly. It never searches for "the next run", so a
bug in the engine's jumps, heap or bounds cannot hide in it. A test (tests/test_certify.py) keeps this file free of
cronproof imports.

It can check any program's answer, not just cronproof's:

    python -m cronproof.certify answer.json     (or - for stdin; exit 0 = certified, 1 = refused, 2 = bad input)

where answer.json is what `cronproof next ... --json --certify` prints:
{"expression": "30 2 * * *", "tz": "America/New_York", "gap": "shift", "overlap": "first",
 "direction": "next", "from": "2027-03-13T12:00:00+00:00", "n": 2, "runs": ["2027-03-14T03:00:00-04:00", ...]}
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UTC = timezone.utc
_MONTHS = {n: i + 1 for i, n in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
_DAYS = {n: i for i, n in enumerate("SUN MON TUE WED THU FRI SAT".split())}
_MACROS = {"@YEARLY": "0 0 1 1 *", "@ANNUALLY": "0 0 1 1 *", "@MONTHLY": "0 0 1 * *", "@WEEKLY": "0 0 * * 0",
           "@DAILY": "0 0 * * *", "@MIDNIGHT": "0 0 * * *", "@HOURLY": "0 * * * *"}
_BOUNDS = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
_NUM = re.compile(r"[0-9]+\Z")


class Refused(Exception):
    """The answer is not certified. The message says why."""


@dataclass
class Rule:
    minutes: set = field(default_factory=set)
    hours: set = field(default_factory=set)
    doms: set = field(default_factory=set)
    months: set = field(default_factory=set)
    dows: set = field(default_factory=set)       # 0 = Sunday .. 6
    dom_last: bool = False                       # L
    dow_last: set = field(default_factory=set)   # dL: weekdays
    dow_nth: set = field(default_factory=set)    # d#k: (weekday, k)
    dom_star: bool = False                       # D1: field text starts with * or ?
    dow_star: bool = False


def _number(text: str, which: int) -> int:
    lo, hi = _BOUNDS[which]
    if _NUM.match(text):
        n = int(text)
    elif which == 3 and text.upper() in _MONTHS:
        n = _MONTHS[text.upper()]
    elif which == 4 and text.upper() in _DAYS:
        n = _DAYS[text.upper()]
    else:
        raise Refused(f"cannot read {text!r}")
    if not lo <= n <= hi:
        raise Refused(f"{text!r} is out of range")
    return n


def read(expression: str) -> Rule:
    """Read a cron expression into sets, without using cronproof's parser."""
    text = expression.strip()
    text = _MACROS.get(text.upper(), text)
    parts = text.split()
    if len(parts) != 5:
        raise Refused(f"cannot read {expression!r}: it needs 5 fields")
    rule = Rule()
    targets = (rule.minutes, rule.hours, rule.doms, rule.months, rule.dows)
    for which, part in enumerate(parts):
        lo, hi = _BOUNDS[which]
        if which == 4:
            hi = 6 if part[:1] in "*?" else 7
        for item in part.split(","):
            up = item.upper()
            if which == 2 and up == "L":
                rule.dom_last = True
                continue
            if which == 4 and "#" in up:
                d, k = up.split("#", 1)
                if not _NUM.match(k) or not 1 <= int(k) <= 5:
                    raise Refused(f"cannot read {item!r}")
                rule.dow_nth.add((_number(d, 4) % 7, int(k)))
                continue
            if which == 4 and up.endswith("L") and len(up) > 1:
                rule.dow_last.add(_number(up[:-1], 4) % 7)
                continue
            base, _, step = item.partition("/")
            n = 1
            if step:
                if not _NUM.match(step) or int(step) == 0:
                    raise Refused(f"cannot read {item!r}")
                n = int(step)
            if base in ("*", "?"):
                a, b = lo, hi
            elif "-" in base:
                x, y = base.split("-", 1)
                a, b = _number(x, which), _number(y, which)
                if which == 4 and y.upper() == "SUN" and x.upper() != "SUN":
                    b = 7  # P8: MON-SUN is the whole week
                if a > b:
                    raise Refused(f"cannot read {item!r}: reversed range")
            else:
                a = _number(base, which)
                b = hi if step else a
            values = range(a, b + 1, n)
            targets[which].update(v % 7 for v in values) if which == 4 else targets[which].update(values)
    rule.dom_star = parts[2][:1] in "*?"
    rule.dow_star = parts[4][:1] in "*?"
    return rule


def _month_length(y: int, m: int) -> int:
    if m == 2:
        return 29 if (y % 4 == 0 and y % 100 != 0) or y % 400 == 0 else 28
    return 30 if m in (4, 6, 9, 11) else 31


def day_matches(rule: Rule, d: date) -> bool:
    """D1-D5 for one calendar day."""
    if d.month not in rule.months:
        return False
    last = _month_length(d.year, d.month)
    weekday = d.isoweekday() % 7  # Sunday = 0
    dom = d.day in rule.doms or (rule.dom_last and d.day == last)
    dow = (weekday in rule.dows or (weekday in rule.dow_last and d.day + 7 > last)
           or (weekday, (d.day - 1) // 7 + 1) in rule.dow_nth)
    if rule.dom_star or rule.dow_star:
        return dom and dow
    return dom or dow


def _readings(wall: datetime, tz) -> list:
    """Every instant whose local wall-clock time in tz is `wall`: 1 normally, 2 in an overlap, 0 in a gap."""
    out = []
    for fold in (0, 1):
        instant = wall.replace(tzinfo=tz, fold=fold).astimezone(UTC)
        if instant.astimezone(tz).replace(tzinfo=None, fold=0) == wall and instant not in out:
            out.append(instant)
    return sorted(out)


def _gap_end(wall: datetime, tz) -> datetime:
    """The first instant after the gap that swallows `wall`: the first instant whose local time is past it."""
    a, b = sorted(wall.replace(tzinfo=tz, fold=f).astimezone(UTC) for f in (0, 1))
    lo, hi = a - timedelta(seconds=1), b  # local(lo) < wall < local(hi)
    while hi - lo > timedelta(seconds=1):
        mid = lo + timedelta(seconds=(hi - lo) // timedelta(seconds=1) // 2)
        if mid.astimezone(tz).replace(tzinfo=None) > wall:
            hi = mid
        else:
            lo = mid
    return hi


def day_runs(rule: Rule, d: date, tz, gap: str, overlap: str) -> set:
    """T1-T4: the instants at which the schedule runs because of the wall-clock minutes of day d."""
    out = set()
    if not day_matches(rule, d):
        return out
    for h in sorted(rule.hours):
        for m in sorted(rule.minutes):
            wall = datetime(d.year, d.month, d.day, h, m)
            found = _readings(wall, tz)
            if found:
                out.update(found if overlap == "all" else found[:1])
            elif gap == "shift":
                out.add(_gap_end(wall, tz))
    return out


def can_ever_run(rule: Rule) -> bool:
    """Is there any day, in any year, that matches? The 28 years 2000-2027 hold every month in every length it can
    have, starting on every weekday (leap Februaries too: Feb 1 moves 5 weekdays every 4 years), so checking them is
    enough."""
    return any(day_matches(rule, date(y, m, 1) + timedelta(days=i))
               for y in range(2000, 2028) for m in sorted(rule.months) for i in range(_month_length(y, m)))


def _days(lo: date, hi: date, months: set):
    """The calendar days from lo to hi, skipping whole months that cannot match."""
    d = lo
    while d <= hi:
        if d.month not in months:
            d = date(d.year + (d.month == 12), d.month % 12 + 1, 1) if d.year < 9999 or d.month < 12 else hi
            if d == hi and hi.month not in months:
                return
            continue
        yield d
        if d == date.max:
            return
        d += timedelta(days=1)


@dataclass
class Certificate:
    runs: int
    days_checked: int
    span: str


def certify(expression: str, tz, gap: str, overlap: str, start: datetime, runs: list,
            direction: str = "next", n: int | None = None) -> Certificate:
    """Raise Refused unless `runs` is exactly the first len(runs) runs after `start` (before it, for prev).

    With n given, an answer shorter than n is certified only for a schedule that can never run.
    """
    if gap not in ("shift", "skip") or overlap not in ("first", "all") or direction not in ("next", "prev"):
        raise Refused("gap must be shift|skip, overlap first|all, direction next|prev")
    if isinstance(tz, str):
        try:
            tz = UTC if tz.upper() == "UTC" else ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError, OSError) as e:
            raise Refused(f"unknown time zone {tz!r}") from e
    if start.tzinfo is None or any(r.tzinfo is None for r in runs):
        raise Refused("every time must carry an offset")
    rule = read(expression)
    start = start.astimezone(UTC)
    utc = [r.astimezone(UTC) for r in runs]
    forward = direction == "next"
    for i, r in enumerate(utc):
        if (r <= start) if forward else (r >= start):
            raise Refused(f"run {i + 1} ({runs[i].isoformat()}) is not {'after' if forward else 'before'} the start")
        if i and ((r <= utc[i - 1]) if forward else (r >= utc[i - 1])):
            raise Refused(f"run {i + 1} ({runs[i].isoformat()}) is out of order or repeated")
    if not utc:
        if n is not None and n > 0 and can_ever_run(rule):
            raise Refused("the answer is empty, but the schedule does run on some days")
        return Certificate(0, 0, "never: no day of any year matches")
    if n is not None and len(utc) < n and not can_ever_run(rule):
        raise Refused("impossible: runs given for a schedule that never runs")
    if n is not None and len(utc) > n:
        raise Refused(f"{len(utc)} runs given, {n} asked for")
    if n is not None and len(utc) < n:
        raise Refused(f"only {len(utc)} of {n} runs given; a shorter answer is not certified")
    first, last = (start, utc[-1]) if forward else (utc[-1], start)
    lo = first.astimezone(tz).date() - timedelta(days=1) if first.date() > date.min else first.date()
    hi = last.astimezone(tz).date() + timedelta(days=1) if last.date() < date.max else last.date()
    expected, checked = [], 0
    for d in _days(lo, hi, rule.months):
        checked += 1
        for r in day_runs(rule, d, tz, gap, overlap):
            if first < r < last or r == (last if forward else first):
                expected.append(r)
    expected.sort(reverse=not forward)
    given = set(utc)
    for r in expected:
        if r not in given:
            local = r.astimezone(tz).isoformat()
            raise Refused(f"missing run {local}: the schedule runs then, and it lies inside the answer's span")
    wanted = set(expected)
    for i, r in enumerate(utc):
        if r not in wanted:
            raise Refused(f"run {i + 1} ({runs[i].isoformat()}) is not a run of this schedule")
    return Certificate(len(utc), checked, f"{lo.isoformat()} to {hi.isoformat()}")


def from_json(obj: dict) -> Certificate:
    """Check an answer in the JSON form that `cronproof next|prev --json --certify` prints."""
    try:
        start = datetime.fromisoformat(obj["from"])
        runs = [datetime.fromisoformat(r) for r in obj["runs"]]
        n = obj.get("n")
        return certify(obj["expression"], obj.get("tz", "UTC"), obj.get("gap", "shift"), obj.get("overlap", "first"),
                       start, runs, obj.get("direction", "next"), int(n) if n is not None else None)
    except (KeyError, TypeError, ValueError) as e:
        raise Refused(f"bad answer file: {e}") from None


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python -m cronproof.certify ANSWER.json   (- for stdin)", file=sys.stderr)
        return 2
    try:
        text = sys.stdin.read() if argv[0] == "-" else open(argv[0], encoding="utf-8").read()
        obj = json.loads(text)
    except (OSError, ValueError) as e:
        print(f"certify: cannot read the answer: {e}", file=sys.stderr)
        return 2
    try:
        cert = from_json(obj)
    except Refused as e:
        print(f"REFUSED: {e}")
        return 1
    print(f"CERTIFIED: {cert.runs} runs; every matching minute of {cert.days_checked} days ({cert.span}) checked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
