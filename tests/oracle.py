"""A brute-force reference implementation of SPEC D1-D6 and T1-T4, written to be obviously right, not fast.

It shares no code with the engine except the parsed value sets (the parser has its own table tests). It walks real
time one UTC minute at a time, looks at the wall clock, and applies the spec's words directly:

- a matching wall minute seen on the first pass fires (T1, T3 first);
- seen again on a second pass (fold=1) it fires only with overlap="all" (T3);
- when the wall clock jumps forward, the skipped wall minutes are checked one by one, and if any matches, the
  first instant after the jump fires once with gap="shift" (T2, T4).

Valid for instants whose zone offsets are whole minutes (every zone from 1973 on).
"""

import calendar
from datetime import datetime, timedelta, timezone

UTC = timezone.utc
MIN = timedelta(minutes=1)


def _weekday(y, m, d):
    """Cron weekday, 0 = Sunday. Zeller-free: count from a known Sunday."""
    return (datetime(y, m, d).toordinal()) % 7  # date(1, 1, 7) is a Sunday and has ordinal 7


def day_matches(f, y, m, d):
    """SPEC D1-D5, spelled out."""
    length = calendar.monthrange(y, m)[1]
    wd = _weekday(y, m, d)
    dom_hit = d in f.doms or (f.dom_last and d == length)
    dow_hit = wd in f.dows
    for want_wd, k in f.dow_nth:
        if want_wd != wd:
            continue
        nth_from_start = (d - 1) // 7 + 1
        is_last = d + 7 > length
        if (k == -1 and is_last) or k == nth_from_start:
            dow_hit = True
    if f.dom_star or f.dow_star:
        return dom_hit and dow_hit
    return dom_hit or dow_hit


def wall_matches(f, w):
    return (w.minute in f.minutes and w.hour in f.hours and w.month in f.months
            and day_matches(f, w.year, w.month, w.day))


def fires_between(f, tz, start, end, gap="shift", overlap="first"):
    """All fire instants t with start < t < end (aware datetimes), by scanning every minute."""
    u = start.astimezone(UTC).replace(second=0, microsecond=0) + MIN
    stop = end.astimezone(UTC)
    prev_local = (u - MIN).astimezone(tz)
    prev_wall = prev_local.replace(tzinfo=None, fold=0)
    out = []
    while u < stop:
        local = u.astimezone(tz)
        wall = local.replace(tzinfo=None, fold=0)
        fire = False
        if wall_matches(f, wall) and (local.fold == 0 or overlap == "all"):
            fire = True
        if wall - prev_wall > MIN and gap == "shift":  # wall clock jumped forward over some minutes
            s = prev_wall + MIN
            while s < wall:
                if wall_matches(f, s):
                    fire = True
                    break
                s += MIN
        if fire and u > start:
            out.append(u)
        prev_wall = wall
        u += MIN
    return out
