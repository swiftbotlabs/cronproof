"""Plain-English description of a schedule. It reads the parsed value sets, so it describes what the schedule does,
including the OR and AND day rules (D1-D3), not what the text looks like."""

from __future__ import annotations

from ._parse import Fields

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
ORDINALS = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", -1: "last"}


def join(words: list) -> str:
    if len(words) == 1:
        return words[0]
    return ", ".join(words[:-1]) + " and " + words[-1]


def runs(values) -> list:
    """[(start, end), ...] for runs of consecutive integers."""
    vals = sorted(values)
    out = []
    for v in vals:
        if out and v == out[-1][1] + 1:
            out[-1] = (out[-1][0], v)
        else:
            out.append((v, v))
    return out


def ranged(values, name=str) -> str:
    parts = []
    for a, b in runs(values):
        if a == b:
            parts.append(name(a))
        elif b == a + 1:
            parts += [name(a), name(b)]
        else:
            parts.append(f"{name(a)} through {name(b)}")
    return join(parts)


def _step(values, lo, hi):
    """The step s if values are exactly lo, lo+s, lo+2s, ... up to hi, else None."""
    vals = sorted(values)
    if len(vals) < 2 or vals[0] != lo:
        return None
    s = vals[1] - vals[0]
    if vals == list(range(lo, hi + 1, s)) and s > 1:
        return s
    return None


def _nth(n):
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _hhmm(h, m):
    return f"{h:02d}:{m:02d}"


def time_phrase(f: Fields) -> str:
    mins, hours = sorted(f.minutes), sorted(f.hours)
    all_m, all_h = len(mins) == 60, len(hours) == 24
    hour_runs = runs(hours)
    if all_m and all_h:
        return "every minute"
    if all_m:
        if len(hour_runs) == 1:
            a, b = hour_runs[0]
            return f"every minute from {_hhmm(a, 0)} through {_hhmm(b, 59)}"
        return f"every minute of the hours {ranged(hours, lambda h: f'{h:02d}:00')}"
    if len(mins) * len(hours) <= 6:
        return "at " + join([_hhmm(h, m) for h in hours for m in mins])
    step = _step(mins, 0, 59)
    if step:
        what = f"every {step} minutes"
    elif mins == [0]:
        what = "every hour, on the hour"
    elif len(mins) == 1:
        what = f"at {mins[0]} minutes past the hour"
    else:
        what = f"at minutes {ranged(mins)} past the hour"
    if all_h:
        return what.replace("past the hour", "past every hour")
    hstep = _step(hours, 0, 23)
    if hstep and mins == [0]:
        return f"every {hstep} hours, on the hour"
    if hstep:
        return f"{what}, every {hstep} hours"
    if len(hour_runs) == 1:
        a, b = hour_runs[0]
        return f"{what}, from {_hhmm(a, mins[0])} through {_hhmm(b, mins[-1])}"
    return f"{what}, during the hours {ranged(hours, lambda h: f'{h:02d}:00')}"


def _dom_phrase(f: Fields) -> str:
    parts = []
    if f.doms:
        if len(f.doms) == 31:
            parts.append("every day of the month")
        else:
            step = _step(f.doms, 1, 31)
            if step:
                vals = sorted(f.doms)
                shown = ", ".join(map(str, vals[:3])) + (f", ..., {vals[-1]}" if len(vals) > 3 else "")
                parts.append(f"every {_nth(step)} day of the month ({shown})")
            else:
                parts.append(("day " if len(f.doms) == 1 else "days ") + ranged(f.doms) + " of the month")
    if f.dom_last:
        parts.append("the last day of the month")
    return join(parts)


def _dow_phrase(f: Fields) -> str:
    parts = []
    if f.dows:
        parts.append(ranged(f.dows, lambda d: DAYS[d]) if len(f.dows) < 7 else "every day of the week")
    for d, k in sorted(f.dow_nth, key=lambda x: (9 if x[1] == -1 else x[1], x[0])):
        parts.append(f"the {ORDINALS[k]} {DAYS[d]} of the month")
    return join(parts)


def day_phrase(f: Fields) -> str:
    dom_all = len(f.doms) == 31 and not f.dom_last
    dow_all = len(f.dows) == 7
    if (f.dom_star or f.dow_star) and dom_all and dow_all:
        return ""
    if f.dow_star and dow_all and len(f.months) == 1 and f.doms and not f.dom_last and len(f.doms) <= 3:
        month = MONTHS[next(iter(f.months)) - 1]
        return "on " + join([f"{month} {d}" for d in sorted(f.doms)])
    if f.dom_star and f.dow_star:
        if dom_all:
            return "on " + _dow_phrase(f)
        if dow_all:
            return "on " + _dom_phrase(f)
        return f"on {_dom_phrase(f)}, but only when that day is {_dow_phrase(f)}"
    if f.dom_star:
        if dom_all:
            return "on " + _dow_phrase(f)
        return f"on {_dom_phrase(f)}, but only when that day is {_dow_phrase(f)}"
    if f.dow_star:
        if dow_all:
            return "on " + _dom_phrase(f)
        return f"on {_dom_phrase(f)}, but only when that day is {_dow_phrase(f)}"
    return f"on {_dom_phrase(f)}, and also on every {_dow_phrase(f)}"


def month_phrase(f: Fields) -> str:
    if len(f.months) == 12:
        return ""
    return "in " + ranged(f.months, lambda m: MONTHS[m - 1])


def explain(f: Fields) -> str:
    day = day_phrase(f)
    month = "" if day.startswith("on " + MONTHS[min(f.months) - 1] + " ") and len(f.months) == 1 else month_phrase(f)
    text = " ".join(p for p in (time_phrase(f), day, month) if p)
    return text[0].upper() + text[1:]
