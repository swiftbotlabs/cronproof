#!/usr/bin/env python3
"""The harm cronproof prevents, re-runnable: APScheduler 3.11.3 never runs a midnight monthly job on 1 April.

    pip install --target DIR APScheduler==3.11.3      (third-party code: we run it in a sandbox with no network)
    python tools/apscheduler_april.py --vendor DIR [--zone Europe/London] [--year 2027] [--json OUT]

The job is "0 0 1 * *", midnight on the 1st of every month. After each run, APScheduler's scheduler asks the
job's trigger for the next run (apscheduler/schedulers/base.py, _process_jobs:
`job.trigger.get_next_fire_time(run_times[-1], now)`). This script asks the trigger exactly that, from 1 January
through the year, and prints every run it gets and every 1st of the month it leaves out. With --json it also writes
the answer APScheduler gives right after the run before the first gap, in the form `python -m cronproof.certify`
reads (docs/differential/apscheduler-april.json was made this way).

    python tools/apscheduler_april.py --vendor DIR --live

starts a real BackgroundScheduler with the job instead, waits (at most 70 s) for its next run and prints the run
it schedules after that. To get there without waiting a month, start it on a fake clock with libfaketime, e.g.
`FAKETIME="@2027-02-28 23:59:45" TZ=UTC LD_PRELOAD=/path/to/libfaketimeMT.so.1 python tools/apscheduler_april.py
--vendor DIR --live`.

Needs only the standard library and APScheduler. cronproof's answer to the same question:
`cronproof next "0 0 1 * *" --tz Europe/London --from 2027-03-01T00:00Z -n 1 --certify`.
"""

import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

EXPR = "0 0 1 * *"
UTC = timezone.utc


def _short(t: datetime) -> str:
    return f"{t:%b} {t.day}"


def year_of_runs(trigger, tz, year: int):
    """The runs APScheduler's scheduler would make in `year`, each next run asked for the way the scheduler asks."""
    runs = []
    run = trigger.get_next_fire_time(None, datetime(year, 1, 1, tzinfo=tz) - timedelta(seconds=1))
    while run is not None and run.year == year:
        runs.append(run)
        now = run.astimezone(UTC) + timedelta(seconds=1)  # the scheduler wakes up just after the run time
        run = trigger.get_next_fire_time(run, now)
    return runs, run


def live(zone: str) -> int:
    import threading

    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger

    ran = threading.Event()
    sched = BackgroundScheduler(timezone=zone)
    job = sched.add_job(ran.set, CronTrigger.from_crontab(EXPR, timezone=zone), id="monthly")
    sched.start()
    print(f"clock {datetime.now(UTC).isoformat(timespec='seconds')}; next run {job.next_run_time.isoformat()}",
          flush=True)
    try:
        if not ran.wait(70):
            print("no run within 70 s: start it on a clock just before midnight on a 1st (see --help)")
            return 2
        time.sleep(1)  # let the scheduler store the next run time
        print(f"ran; next run {sched.get_job('monthly').next_run_time.isoformat()}")
    finally:
        sched.shutdown(wait=False)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--vendor", help="folder holding APScheduler 3.11.3 (pip install --target DIR APScheduler==3.11.3)")
    p.add_argument("--zone", default="Europe/London")
    p.add_argument("--year", type=int, default=2027, help="1971-2099 (default 2027)")
    p.add_argument("--json", metavar="OUT", help="write APScheduler's answer after the last run before the first gap")
    p.add_argument("--live", action="store_true", help="run a real BackgroundScheduler (see the docstring)")
    args = p.parse_args(argv)
    if not 1971 <= args.year <= 2099:
        p.error("--year must be 1971-2099")
    if args.vendor:
        sys.path.insert(0, args.vendor)
    from importlib.metadata import version

    from apscheduler.triggers.cron import CronTrigger

    if args.live:
        return live(args.zone)
    tz = ZoneInfo(args.zone)
    runs, after = year_of_runs(CronTrigger.from_crontab(EXPR, timezone=args.zone), tz, args.year)
    got = {r.date() for r in runs}
    missing = [date(args.year, m, 1) for m in range(1, 13) if date(args.year, m, 1) not in got]
    print(f'APScheduler {version("apscheduler")}, "{EXPR}" in {args.zone}, {args.year}: '
          + ", ".join(_short(r) for r in runs))
    for day in missing:
        before = max((r for r in runs if r.date() < day), default=None)
        nxt = min((r for r in runs if r.date() > day), default=after)
        print(f"missing: {day.isoformat()} (after the run at {before.isoformat() if before else 'the start'}, "
              f"the next run it schedules is {nxt.isoformat() if nxt else 'none'})")
    if not missing:
        print("missing: none")
    if args.json:
        if not missing:
            print("--json: no gap, nothing written", file=sys.stderr)
            return 1
        before = max((r for r in runs if r.date() < missing[0]), default=None)
        start = before or datetime(args.year, 1, 1, tzinfo=tz) - timedelta(seconds=1)
        after_gap = [r for r in runs if r > start][:2]
        answer = {"expression": EXPR, "tz": args.zone, "gap": "shift", "overlap": "first", "direction": "next",
                  "from": start.astimezone(UTC).isoformat(), "n": len(after_gap),
                  "runs": [r.isoformat() for r in after_gap],
                  "answered_by": f"APScheduler {version('apscheduler')} (tools/apscheduler_april.py)"}
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(answer, fh, indent=2)
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
