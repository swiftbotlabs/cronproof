#!/usr/bin/env python3
"""Differential run: what do other Python cron libraries do around DST changes?

    python3 tools/compare_libs.py run [--vendor DIR] OUT.json   # needs croniter and APScheduler 3.x importable
    python3 tools/compare_libs.py report IN.json OUT.md          # needs nothing but this repository

`run` asks each library for the next 6 run times on a fixed corpus: 12 schedules x 9 zones, each starting 6 hours
before every DST change of 2027 in that zone (and Pacific/Apia's skipped day in 2011). The reference is the
brute-force oracle in tests/oracle.py, never cronproof itself. A library's answer is judged against all four DST
policies a reasonable cron could choose (gap shift/skip x overlap first/all). It is only called WRONG when it matches
none of them, and the report says how: a run time that does not exist, a run before the start, a run repeated or
missing, or runs out of order.

The other libraries were run in a sandbox with no network and no access to anything outside one folder
(the README says how), because they are third-party code.
"""

import json
import os
import sys
from datetime import datetime, timedelta, timezone

UTC = timezone.utc
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
N = 6

# Only schedules whose meaning every library agrees on, so that any difference is about DST. (Day-of-week numbers
# are left out on purpose: APScheduler 3's from_crontab reads them with Monday = 0, a documented difference, and it
# has no OR rule for the two day fields. Names are read the same way everywhere.)
SCHEDULES = [
    "30 2 * * *", "0 2 * * *", "30 1 * * *", "0 0 * * *", "*/15 1-3 * * *", "0 * * * *", "*/30 * * * *",
    "45 1 * * SUN", "0 3 * * *", "15 2 * * MON-FRI", "0 1 * * *", "0 0 1 * *",
]
ZONES = ["America/New_York", "Europe/London", "Europe/Dublin", "Australia/Lord_Howe", "America/Santiago",
         "Pacific/Chatham", "America/Havana", "Asia/Tehran", "Pacific/Apia"]
POLICIES = [("shift", "first"), ("shift", "all"), ("skip", "first"), ("skip", "all")]


def _paths(vendor):
    for p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "tests"), vendor):
        if p and p not in sys.path:
            sys.path.insert(0, p)


def transitions(zone, year):
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(zone)
    t, end, out = datetime(year, 1, 1, tzinfo=UTC), datetime(year + 1, 1, 1, tzinfo=UTC), []
    while t < end:
        if t.astimezone(tz).utcoffset() != (t + timedelta(hours=1)).astimezone(tz).utcoffset():
            out.append(t + timedelta(hours=1))
        t += timedelta(hours=1)
    return out


def corpus():
    cases = []
    for zone in ZONES:
        years = [2011] if zone == "Pacific/Apia" else [2027]
        for year in years:
            for change in transitions(zone, year):
                if zone == "Pacific/Apia" and not (change.month == 12 and change.day >= 29):
                    continue
                start = (change - timedelta(hours=6)).replace(minute=0)
                for expr in SCHEDULES:
                    cases.append({"expr": expr, "zone": zone, "start": start.isoformat()})
    return cases


def _croniter(expr, zone, start):
    from zoneinfo import ZoneInfo
    from croniter import croniter
    it = croniter(expr, start.astimezone(ZoneInfo(zone)))
    return [it.get_next(datetime) for _ in range(N)]


def _apscheduler(expr, zone, start):
    from apscheduler.triggers.cron import CronTrigger
    trig = CronTrigger.from_crontab(expr, timezone=zone)
    # get_next_fire_time() returns the first fire time at or after `now`; ask for strictly after `start`
    out, prev, now = [], None, start + timedelta(microseconds=1)
    for _ in range(N):
        nxt = trig.get_next_fire_time(prev, now)
        if nxt is None:
            break
        out.append(nxt)
        # in UTC: adding to an aware local time drops `fold` and can step back an hour inside an overlap
        prev = nxt
        now = nxt.astimezone(UTC) + timedelta(microseconds=1)
    return out


LIBS = {"croniter": _croniter, "APScheduler": _apscheduler}


def run(out_path, vendor=None):
    _paths(vendor)
    import importlib.metadata as md
    from cronproof import Cron
    from oracle import fires_between
    versions = {}
    for lib, dist in (("croniter", "croniter"), ("APScheduler", "APScheduler")):
        try:
            versions[lib] = md.version(dist)
        except md.PackageNotFoundError:
            versions[lib] = "?"
    results = []
    for case in corpus():
        start = datetime.fromisoformat(case["start"])
        ref = Cron(case["expr"], tz=case["zone"])
        horizon = ref.take(start, N + 2, )[-1].astimezone(UTC) + timedelta(minutes=1)
        truth = {f"{g}/{o}": [t.isoformat() for t in fires_between(ref.fields, ref.tz, start, horizon, g, o)]
                 for g, o in POLICIES}
        row = dict(case, truth=truth, cronproof=[t.astimezone(UTC).isoformat() for t in ref.take(start, N)], libs={})
        for lib, fn in LIBS.items():
            try:
                got = fn(case["expr"], case["zone"], start)
                row["libs"][lib] = {"utc": [t.astimezone(UTC).isoformat() for t in got],
                                    "local": [t.isoformat() for t in got]}
            except Exception as e:  # a crash is a result too
                row["libs"][lib] = {"error": f"{type(e).__name__}: {e}"[:200]}
        results.append(row)
    with open(out_path, "w") as fh:
        json.dump({"versions": versions, "python": sys.version.split()[0], "n": N, "results": results}, fh, indent=1)
    print(f"{len(results)} cases -> {out_path}")


# ---- judging and the report (no third-party code needed) ----

def _gap_fold0_reading(t, expr, zone):
    """True if instant t is a matching wall time inside a DST gap read with the offset from before the gap
    (what datetime.replace(tzinfo=zone) gives for a time that does not exist, PEP 495 fold=0)."""
    from cronproof import Cron
    from cronproof._zone import GAP, classify
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(zone)
    off_before = (t - timedelta(hours=3)).astimezone(tz).utcoffset()
    wall = (t + off_before).replace(tzinfo=None)
    return classify(wall, tz)[0] == GAP and Cron(expr).matches(wall)


def judge(got_utc, start, truth, expr=None, zone=None):
    """('ok', policies, None) or (kind, reason, index of the first run that differs from the default policy).

    kind is 'bug' (no reading of cron allows it: a run before the start, a repeat, a run out of order, a normal run
    left out) or 'differs' (a run inside a DST gap placed at its old-offset reading instead of after the gap)."""
    got = [datetime.fromisoformat(s) for s in got_utc]
    matched = [p for p, want in truth.items() if [datetime.fromisoformat(s) for s in want[:len(got)]] == got]
    if matched and len(got) == N:
        return "ok", matched, None
    default = [datetime.fromisoformat(s) for s in truth["shift/first"]]
    idx = next((k for k, (a, b) in enumerate(zip(got, default)) if a != b), min(len(got), len(default)))
    if any(t <= start for t in got):
        return "bug", "returned a run at or before the start time", idx
    if any(b == a for a, b in zip(got, got[1:])):
        return "bug", "returned the same run twice", idx
    if any(b < a for a, b in zip(got, got[1:])):
        return "bug", "runs out of order", idx
    allowed = set()
    for want in truth.values():
        allowed |= {datetime.fromisoformat(s) for s in want}
    for t in got:
        if t not in allowed:
            if expr and _gap_fold0_reading(t, expr, zone):
                return "differs", "a run inside the DST gap is placed at its old-offset reading, later than the gap", idx
            return "bug", "ran at a time no reading of the schedule allows", idx
    return "bug", "left out a run that every DST policy keeps", idx


def _local(s, zone):
    from zoneinfo import ZoneInfo
    return datetime.fromisoformat(s).astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M %z")


def report(in_path, out_path):
    _paths(None)
    with open(in_path) as fh:
        data = json.load(fh)
    libs = list(LIBS)
    lines = ["# Differential run: other cron libraries around DST changes", "",
             f"Generated by `python3 tools/compare_libs.py report` from a run with Python {data['python']}, "
             + ", ".join(f"{k} {v}" for k, v in data["versions"].items()) + ".",
             "", f"{len(data['results'])} cases: {len(SCHEDULES)} schedules x {len(ZONES)} zones, each starting 6 hours"
             " before a real DST change (every change of 2027, and Pacific/Apia's skipped day in December 2011), "
             f"asking for the next {data['n']} runs. The reference is the brute-force oracle (`tests/oracle.py`), not "
             "cronproof. An answer is **ok** if it equals the oracle under any of the four DST policies (gap "
             "shift/skip x overlap first/all). Otherwise it is a **bug** when no reading of the schedule allows it (a "
             "normal run left out, a repeat, a run before the start), or **differs** when it places a run from inside "
             "a DST gap at its old-offset reading (for example 03:30 instead of 03:00 for a 02:30 job in New York): a "
             "possible choice, but not what cron(8) does and not one of the four policies.", ""]
    summary = {lib: {"ok": 0, "differs": 0, "bug": 0, "crashed": 0} for lib in libs + ["cronproof"]}
    rows = []
    for row in data["results"]:
        start = datetime.fromisoformat(row["start"])
        verdict, why, _ = judge(row["cronproof"], start, row["truth"], row["expr"], row["zone"])
        summary["cronproof"][verdict] += 1
        for lib in libs:
            res = row["libs"][lib]
            if "error" in res:
                summary[lib]["crashed"] += 1
                rows.append((lib, row, "crashed", res["error"], None))
                continue
            verdict, why, idx = judge(res["utc"], start, row["truth"], row["expr"], row["zone"])
            summary[lib][verdict] += 1
            if verdict != "ok":
                rows.append((lib, row, verdict, why, idx))
    lines += ["| Library | ok | differs | bug | crashed |", "| --- | --- | --- | --- | --- |"]
    for lib, s in summary.items():
        lines.append(f"| {lib} | {s['ok']} | {s['differs']} | {s['bug']} | {s['crashed']} |")
    lines += ["", "## Every answer that is not ok, at the first run that differs", "",
              "| Library | Zone | Schedule | Start (UTC) | Kind | What happened | Run # | Library said | Oracle (cron(8) policy) |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for lib, row, kind, why, idx in sorted(rows, key=lambda r: (r[0], r[2], r[1]["zone"], r[1]["expr"], r[1]["start"])):
        zone = row["zone"]
        got = row["libs"][lib].get("utc", [])
        want = row["truth"]["shift/first"]
        said = _local(got[idx], zone) if idx is not None and idx < len(got) else "-"
        exp = _local(want[idx], zone) if idx is not None and idx < len(want) else "-"
        lines.append(f"| {lib} | {zone} | `{row['expr']}` | {row['start'][:16]} | {kind} | {why} | "
                     f"{'' if idx is None else idx + 1} | {said} | {exp} |")
    lines += ["", "## One miss, checked by hand", "",
              "The first London row, outside the harness, in a fresh interpreter:", "", "```python",
              "from datetime import datetime, timezone",
              "from apscheduler.triggers.cron import CronTrigger",
              "t = CronTrigger.from_crontab('0 0 1 * *', timezone='Europe/London')",
              "t.get_next_fire_time(None, datetime(2027, 3, 27, 19, tzinfo=timezone.utc))",
              "# APScheduler 3.11.3: 2027-05-01 00:00:00+01:00   (April 1 is missing)",
              "```", "",
              "Midnight on 1 April 2027 exists exactly once in London (the clocks change at 01:00 on 28 March), "
              "so every DST policy runs it.", "",
              "## Why cronie is not in the table", "",
              "cronie is a daemon: it has no call that returns the next run time, so it cannot be asked the same "
              "question. Its DST rule is written in cron(8) and is what cronproof's defaults follow: a job whose "
              "time was skipped by a forward change runs right after the change, and a job whose time repeats "
              "after a backward change runs once. The oracle's `shift/first` column is that rule.", "",
              "The full answers of every library for every case are in [run.json](run.json). To reproduce, see "
              "the README section \"Differential run\"."]
    with open(out_path, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines[6:7 + len(summary) + 2]))


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["run"]:
        vendor = None
        if "--vendor" in args:
            i = args.index("--vendor")
            vendor = args[i + 1]
            del args[i:i + 2]
        run(args[1], vendor)
    elif args[:1] == ["report"] and len(args) == 3:
        report(args[1], args[2])
    else:
        sys.exit(__doc__)
