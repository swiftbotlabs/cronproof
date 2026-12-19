"""Plain-English description of a schedule. It reads the parsed value sets, so it describes what the schedule does,
including the OR and AND day rules (D1-D3), not what the text looks like."""

from __future__ import annotations

import calendar

from ._parse import Fields

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
ORDINALS = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", -1: "last"}


def join(words: list, conj: str = "and") -> str:
    if len(words) == 1:
        return words[0]
    return ", ".join(words[:-1]) + f" {conj} " + words[-1]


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


def ranged(values, name=str, conj: str = "and") -> str:
    parts = []
    for a, b in runs(values):
        if a == b:
            parts.append(name(a))
        elif b == a + 1:
            parts += [name(a), name(b)]
        else:
            parts.append(f"{name(a)} through {name(b)}")
    return join(parts, conj)


def _step(values, lo, hi):
    """The step s if values are exactly lo, lo+s, lo+2s, ... up to hi, else None. Callers never pass every value."""
    vals = sorted(values)
    if len(vals) < 2 or vals[0] != lo:
        return None
    s = vals[1] - vals[0]
    return s if vals == list(range(lo, hi + 1, s)) else None


def _nth(n):
    """2nd, 3rd, 11th, 21st: n is a day-of-month step, 2-30."""
    suffix = "th" if n in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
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


def _dow_phrase(f: Fields, every: bool = False, conj: str = "and") -> str:
    """Weekdays, then k-th and last weekdays. every=True says "every Monday" (after "and also on"); conj="or" is for
    "only when that day is Monday or Friday"."""
    parts = []
    if len(f.dows) == 7:
        parts.append("every day of the week")
    elif f.dows:
        parts.append(("every " if every else "") + ranged(f.dows, lambda d: DAYS[d], conj))
    for d, k in sorted(f.dow_nth, key=lambda x: (x[1] == -1, x[1], x[0])):  # 1st..5th, then last
        parts.append(f"the {ORDINALS[k]} {DAYS[d]} of the month")
    return join(parts, conj)


def day_phrase(f: Fields) -> str:
    dom_all = len(f.doms) == 31 and not f.dom_last
    dow_all = len(f.dows) == 7
    if not (f.dom_star or f.dow_star):  # D2: both fields restricted, either one is enough
        return f"on {_dom_phrase(f)}, and also on {_dow_phrase(f, every=True)}"
    # D3: a day must match both fields
    if dom_all and dow_all:
        return ""
    month = min(f.months)
    if (dow_all and len(f.months) == 1 and f.doms and not f.dom_last and len(f.doms) <= 3
            and max(f.doms) <= calendar.monthrange(2000, month)[1]):  # 2000 has a 29 February; June has no 31st
        return "on " + join([f"{MONTHS[month - 1]} {d}" for d in sorted(f.doms)])
    if dom_all:
        return "on " + _dow_phrase(f)
    if dow_all:
        return "on " + _dom_phrase(f)
    return f"on {_dom_phrase(f)}, but only when that day is {_dow_phrase(f, conj='or')}"


def month_phrase(f: Fields) -> str:
    if len(f.months) == 12:
        return ""
    return "in " + ranged(f.months, lambda m: MONTHS[m - 1])


def explain(f: Fields) -> str:
    day = day_phrase(f)
    month = "" if day.startswith("on " + MONTHS[min(f.months) - 1] + " ") and len(f.months) == 1 else month_phrase(f)
    text = " ".join(p for p in (time_phrase(f), day, month) if p)
    return text[0].upper() + text[1:]
