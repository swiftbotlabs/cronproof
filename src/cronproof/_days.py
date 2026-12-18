"""Which days of a month match (SPEC rules D1-D6), and whether a schedule can fire at all (N4)."""

from __future__ import annotations

import calendar

from ._parse import Fields


def month_length(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]  # D6: proleptic Gregorian


def first_weekday(year: int, month: int) -> int:
    """Cron weekday (0 = Sunday) of the 1st of the month."""
    return (calendar.weekday(year, month, 1) + 1) % 7


def days_in_shape(f: Fields, length: int, first_wd: int) -> tuple:
    """Matching days of a month that has `length` days and starts on cron weekday `first_wd`.

    The answer depends only on these two numbers, which is what makes the never-fires check exact (N4).
    """
    dom_days = {d for d in f.doms if d <= length}
    if f.dom_last:
        dom_days.add(length)  # D4
    dow_days = set()
    for d in range(1, length + 1):
        wd = (first_wd + d - 1) % 7
        if wd in f.dows:
            dow_days.add(d)
    for wd, k in f.dow_nth:  # D5
        first = 1 + (wd - first_wd) % 7  # first day of the month with weekday wd
        if k == -1:
            day = first + 7 * ((length - first) // 7)
        else:
            day = first + 7 * (k - 1)
        if day <= length:
            dow_days.add(day)
    if f.dom_star or f.dow_star:
        days = dom_days & dow_days  # D3
    else:
        days = dom_days | dow_days  # D2
    return tuple(sorted(days))


def month_days(f: Fields, year: int, month: int) -> tuple:
    if month not in f.months:
        return ()
    return days_in_shape(f, month_length(year, month), first_weekday(year, month))


def _lengths(month: int):
    return (28, 29) if month == 2 else (month_length(2001, month),)


def can_ever_fire(f: Fields) -> bool:
    """N4. Every (month, length, first weekday) combination occurs in the 400-year Gregorian cycle, so checking the
    combinations is exact."""
    for m in f.months:
        for length in _lengths(m):
            for wd in range(7):
                if days_in_shape(f, length, wd):
                    return True
    return False


def year_types_without_fire(f: Fields) -> list:
    """Kinds of year (leap or not, weekday of 1 January) in which the schedule never fires. Empty means every year."""
    missing = []
    for leap in (False, True):
        for jan1 in range(7):
            wd = jan1
            hit = False
            for m in range(1, 13):
                length = 29 if (m == 2 and leap) else _lengths(m)[0]
                if m in f.months and days_in_shape(f, length, wd):
                    hit = True
                    break
                wd = (wd + length) % 7
            if not hit:
                missing.append((leap, jan1))
    return missing
