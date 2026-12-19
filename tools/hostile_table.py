#!/usr/bin/env python3
"""Hostile cases, timed, and what two other Python cron libraries answer for the same questions.

    python tools/hostile_table.py measure OUT.json                # cronproof only: answers, certificates, times
    python tools/hostile_table.py others OUT.json [--vendor DIR]  # croniter + APScheduler 3.x on the same cases
    python tools/hostile_table.py report OURS.json OTHERS.json OUT.md
    # as published: docs/hostile-data/{cronproof,others}.json -> docs/hostile.md (+ docs/hostile-notes.md)

The cases are the corners where cron engines go wrong: leap days across 2100 (not a leap year), February 30,
months without a 31st, the 5th Monday of February, the day-of-month/day-of-week OR rule, steps bigger than the
field, the first and last minutes of the calendar (years 1 and 9999), and a day that a time zone skipped entirely.
Every question is "the next (or previous) N runs strictly after (before) this instant".

cronproof's answers are not taken on trust: each one is passed to the independent checker (cronproof.certify, a
separate implementation that shares no code with the engine), and the report says whether it was certified.
`others` runs third-party code, so it is meant to run in a sandbox with no network (the README says how); it does
not import cronproof, so the sandbox needs only this file and the two libraries.
"""

import json
import statistics
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[1]

# id, what it probes, expression, zone, start (UTC), n, direction
CASES = [
    ("leap-2100", "29 Feb across 2100, which is not a leap year", "0 0 29 2 *", "UTC", "2096-03-01T00:00", 2, "next"),
    ("leap-prev", "the same, backwards", "0 0 29 2 *", "UTC", "2104-01-01T00:00", 2, "prev"),
    ("feb-30", "February 30 never exists", "0 0 30 2 *", "UTC", "2027-01-01T00:00", 1, "next"),
    ("apr-31", "April 31 never exists", "0 0 31 4 *", "UTC", "2027-01-01T00:00", 1, "next"),
    ("short-months", "the 31st skips short months", "0 0 31 * *", "UTC", "2027-01-31T00:00", 4, "next"),
    ("last-day", "last day of the month (L)", "0 0 L * *", "UTC", "2028-01-15T00:00", 3, "next"),
    ("5th-monday-feb", "5th Monday of February: only when 29 February is a Monday",
     "0 0 * 2 MON#5", "UTC", "2027-01-01T00:00", 2, "next"),
    ("5th-monday-num", "the same with a number for Monday", "0 0 * 2 1#5", "UTC", "2027-01-01T00:00", 2, "next"),
    ("2nd-friday", "2nd Friday of every month", "0 0 * * FRI#2", "UTC", "2027-01-01T00:00", 3, "next"),
    ("last-friday", "last Friday of the month (5L)", "0 0 * * 5L", "UTC", "2027-01-01T00:00", 2, "next"),
    ("or-rule", "both day fields set: cron runs on the 13th OR on Fridays", "0 0 13 * FRI", "UTC",
     "2027-01-01T00:00", 3, "next"),
    ("or-rule-never-dom", "31 February OR a Monday in February: the Mondays still run", "0 0 31 2 MON", "UTC",
     "2027-01-01T00:00", 2, "next"),
    ("star-step-and", "'*/2' in day-of-month makes it the AND rule", "0 0 */2 * MON", "UTC", "2027-01-01T00:00", 3,
     "next"),
    ("star-step-dow", "'*/2' in day-of-week, '*' in day-of-month: only the even weekdays", "0 0 * * */2", "UTC",
     "2027-01-01T00:00", 4, "next"),
    ("range-step-or", "'1-31/2' does not start with '*', so the OR rule holds", "0 0 1-31/2 * MON", "UTC",
     "2027-01-01T00:00", 4, "next"),
    ("step-59", "a step that fits once per hour", "*/59 * * * *", "UTC", "2027-01-01T00:00", 3, "next"),
    ("step-1000", "a step bigger than the field", "*/1000 * * * *", "UTC", "2027-01-01T00:30", 2, "next"),
    ("step-25-hours", "a step bigger than the hours in a day", "0 */25 * * *", "UTC", "2027-01-01T00:30", 2, "next"),
    ("year-9999", "the last runs of the calendar", "0 0 * * *", "UTC", "9999-12-30T00:00", 3, "next"),
    ("year-1", "the first runs of the calendar, backwards", "0 0 * * *", "UTC", "0001-01-03T00:00", 3, "prev"),
    ("never-after-9997", "no 29 February is left before year 10000", "0 0 29 2 *", "UTC", "9997-01-01T00:00", 1,
     "next"),
    ("apia-skipped-day", "Samoa skipped 30 December 2011 entirely", "0 12 30 12 *", "Pacific/Apia",
     "2011-12-01T00:00", 2, "next"),
    ("london-spring", "a monthly job across London's spring change", "0 0 1 * *", "Europe/London",
     "2027-03-27T19:00", 2, "next"),
    ("ny-gap", "a 02:30 job on the night New York skips 02:00-02:59", "30 2 * * *", "America/New_York",
     "2027-03-14T01:00", 2, "next"),
]


def _start(text):
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def _iso(t):
    return t.astimezone(UTC).isoformat(timespec="minutes").replace("+00:00", "Z")


def _timed(fn, repeat=5):
    """(result or {'error': ...}, median seconds over `repeat` runs)."""
    times, result = [], None
    for _ in range(repeat):
        t0 = time.perf_counter()
        try:
            result = fn()
        except Exception as e:  # a crash is a result too
            result = {"error": f"{type(e).__name__}: {e}"[:160]}
        times.append(time.perf_counter() - t0)
    return result, statistics.median(times)


# ---- cronproof ----

def measure(out):
    sys.path.insert(0, str(ROOT / "src"))
    from cronproof import Cron, __version__
    from cronproof.certify import Refused, certify
    rows = []
    for cid, why, expr, zone, start, n, direction in CASES:
        s = _start(start)

        def answer():
            return [_iso(t) for t in Cron(expr, tz=zone).take(s, n, reverse=direction == "prev")]

        got, took = _timed(answer)
        verdict = "error"
        if isinstance(got, list):
            try:
                cert = certify(expr, zone, "shift", "first", s, [datetime.fromisoformat(t) for t in got], direction, n)
                verdict = f"certified ({cert.days_checked} days checked)" if got else "certified: no run in 1-9999"
            except Refused as e:
                verdict = f"REFUSED: {e}"
        rows.append({"id": cid, "answer": got, "seconds": took, "certify": verdict})
    speed = _speed(Cron)
    Path(out).write_text(json.dumps({"version": __version__, "python": sys.version.split()[0], "rows": rows,
                                     "speed": speed}, indent=1) + "\n", encoding="utf-8")
    print(f"{len(rows)} cases, {len(speed)} speed rows -> {out}")
    return 0 if all(r["certify"].startswith("certified") for r in rows) else 1


def _speed(Cron):
    """Times for the inputs the fuzz tests guard (tests/test_fuzz.py, tests/test_hostile.py), measured here."""
    from cronproof import CronError
    from cronproof._check import check
    s = _start("2027-01-01T00:00")
    long_list = ",".join(str(i % 60) for i in range(400))[:1024].rstrip(",")
    cases = [
        ("parse a 1024-character list", lambda: Cron(long_list)),
        ("reject 1025 characters", lambda: _raises(CronError, Cron, "1" * 1025)),
        ("reject 100 000 characters", lambda: _raises(CronError, Cron, "* " * 50000)),
        ("next run of a schedule that never runs (0 0 30 2 *)", lambda: Cron("0 0 30 2 *").next(s)),
        ("next run of the 5th Monday of February", lambda: Cron("0 0 * 2 1#5").next(s)),
        ("next 1000 runs of * * * * *", lambda: Cron("* * * * *").take(s, 1000)),
        ("next 1000 runs, every minute, Europe/London, across the spring change",
         lambda: Cron("* * * * *", tz="Europe/London").take(_start("2027-03-28T00:30"), 1000)),
        ("previous run of the 5th Monday of February, from year 9999", lambda: _rare_back(Cron)),
        ("check(): two years of DST notes, Europe/London", lambda: check(Cron("* 1 * * *", tz="Europe/London"), s)),
    ]
    return [{"what": what, "seconds": _timed(fn, 7)[1]} for what, fn in cases]


def _raises(exc, fn, *args):
    try:
        fn(*args)
    except exc:
        return True
    raise AssertionError("did not raise")


def _rare_back(Cron):
    return Cron("0 0 * 2 1#5").prev(_start("9999-01-01T00:00"))


# ---- other libraries (third-party code: run sandboxed) ----

NO_PREV = "no previous-run call"


def _croniter(expr, zone, s, n, direction):
    from zoneinfo import ZoneInfo
    from croniter import CroniterBadDateError, croniter
    it = croniter(expr, s.astimezone(ZoneInfo(zone)))
    step = it.get_prev if direction == "prev" else it.get_next
    out = []
    for _ in range(n):
        try:
            out.append(_iso(step(datetime)))
        except CroniterBadDateError:  # croniter's way of saying "no more runs"
            break
    return out


def _apscheduler(expr, zone, s, n, direction):
    from apscheduler.triggers.cron import CronTrigger
    if direction == "prev":
        return {"error": NO_PREV}
    trig = CronTrigger.from_crontab(expr, timezone=zone)
    # get_next_fire_time() returns the first fire time at or after `now`; ask for strictly after the start
    out, prev, now = [], None, s + timedelta(microseconds=1)
    for _ in range(n):
        nxt = trig.get_next_fire_time(prev, now)
        if nxt is None:
            break
        out.append(_iso(nxt))
        prev, now = nxt, nxt.astimezone(UTC) + timedelta(microseconds=1)
    return out


def others(out, vendor=None):
    if vendor:
        sys.path.insert(0, vendor)
    import importlib.metadata as md
    rows = []
    for cid, _why, expr, zone, start, n, direction in CASES:
        row = {"id": cid}
        for lib, fn in (("croniter", _croniter), ("APScheduler", _apscheduler)):
            got, took = _timed(lambda: fn(expr, zone, _start(start), n, direction))
            row[lib] = {"answer": got, "seconds": took}
        rows.append(row)
    versions = {d: md.version(d) for d in ("croniter", "APScheduler")}
    Path(out).write_text(json.dumps({"versions": versions, "python": sys.version.split()[0], "rows": rows},
                                    indent=1) + "\n", encoding="utf-8")
    print(f"{len(rows)} cases -> {out}")
    return 0


# ---- report ----

def _show(answer, limit=3):
    if isinstance(answer, dict):
        return "error: " + answer["error"].split(":")[0] + (": " + answer["error"].split(":", 1)[1].strip()[:60]
                                                             if ":" in answer["error"] else "")
    if not answer:
        return "none"
    shown = [a.replace("T00:00Z", "").replace("Z", "") for a in answer[:limit]]
    return ", ".join(shown) + (" ..." if len(answer) > limit else "")


def _ms(seconds):
    return f"{seconds * 1000:.2f} ms" if seconds < 1 else f"{seconds:.2f} s"


REJECTS = ("ValueError", "CroniterNotAlphaError", "CroniterBadCronError")


def _verdict(ours, theirs):
    """Compared with cronproof's certified answer: same, DIFFERS (other runs, or none where runs exist), rejects
    (refuses the expression: unsupported syntax or a stricter rule), n/a (no such call)."""
    if isinstance(theirs, dict):
        if theirs["error"].startswith(REJECTS):
            return "rejects"
        return "n/a" if theirs["error"] == NO_PREV else "CRASH"
    return "same" if theirs == ours else "DIFFERS"


def report(ours_path, others_path, out):
    ours = json.loads(Path(ours_path).read_text(encoding="utf-8"))
    theirs = json.loads(Path(others_path).read_text(encoding="utf-8"))
    by_id = {r["id"]: r for r in theirs["rows"]}
    v = theirs["versions"]
    lines = [
        "# Hostile cases: answers and times",
        "",
        f"Generated by `python tools/hostile_table.py report` from runs with Python {ours['python']}: cronproof "
        f"{ours['version']}, croniter {v['croniter']}, APScheduler {v['APScheduler']} (the other two in a sandbox "
        "with no network). Every question asks for the next (or previous) runs strictly after (before) the start, "
        "in the zone shown; times below are UTC, and a time of 00:00 is shown as the date alone.",
        "",
        "cronproof's answer in every row was passed to the independent checker (`cronproof.certify`, a separate "
        "implementation) and certified. *same*: the other library gave the same instants (croniter says \"no more "
        "runs\" by raising CroniterBadDateError, which counts as none). *DIFFERS*: other instants, or none where "
        "runs exist; each is explained under the table. *rejects*: it refuses the expression. *n/a*: it has no call "
        "for previous runs. Times are the median of 5 runs, for the whole question (parse and all runs).",
        "",
        "| Case | Schedule | Zone | From | cronproof | Checker | croniter | APScheduler |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    counts = {"croniter": {}, "APScheduler": {}}
    for cid, why, expr, zone, start, n, direction in CASES:
        o = next(r for r in ours["rows"] if r["id"] == cid)
        t = by_id[cid]
        cells = []
        for lib in ("croniter", "APScheduler"):
            verdict = _verdict(o["answer"], t[lib]["answer"])
            counts[lib][verdict] = counts[lib].get(verdict, 0) + 1
            shown = {"same": "same", "n/a": "n/a"}.get(verdict, f"**{verdict}**: {_show(t[lib]['answer'])}")
            cells.append(f"{shown} ({_ms(t[lib]['seconds'])})")
        arrow = "before" if direction == "prev" else "after"
        lines.append(f"| {cid}: {why} | `{expr}` | {zone} | {arrow} {start.replace('T00:00', '')} | "
                     f"{_show(o['answer'])} ({_ms(o['seconds'])}) | {o['certify'].split(' (')[0]} | "
                     f"{cells[0]} | {cells[1]} |")
    kinds = ["same", "DIFFERS", "rejects", "CRASH", "n/a"]
    lines += ["", "| Library | " + " | ".join(kinds) + " |", "| --- " * (len(kinds) + 1) + "|"]
    for lib, c in counts.items():
        lines.append(f"| {lib} | " + " | ".join(str(c.get(k, 0)) for k in kinds) + " |")
    lines += ["", "## cronproof speed on the inputs the fuzz tests guard", "",
              "Median of 7 runs on the machine above. The tests allow 20-100 times these (`tests/test_fuzz.py`, "
              "`tests/test_hostile.py`), so slow CI machines still pass; CRONPROOF_TIME_SCALE stretches the limits "
              "further.", "", "| Input | Time |", "| --- | --- |"]
    lines += [f"| {s['what']} | {_ms(s['seconds'])} |" for s in ours["speed"]]
    notes = (ROOT / "docs" / "hostile-notes.md")
    if notes.exists():
        lines += ["", notes.read_text(encoding="utf-8").rstrip()]
    Path(out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(CASES)} rows -> {out}")
    return 0


def main(argv):
    if len(argv) >= 2 and argv[0] == "measure":
        return measure(argv[1])
    if len(argv) >= 2 and argv[0] == "others":
        vendor = argv[argv.index("--vendor") + 1] if "--vendor" in argv else None
        return others(argv[1], vendor)
    if len(argv) == 4 and argv[0] == "report":
        return report(argv[1], argv[2], argv[3])
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
