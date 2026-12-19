"""Find matching wall-clock minutes by jumping over whole months, days and hours (N6), then turn them into ordered
instants (T4, N1).
"""

from __future__ import annotations

import heapq
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta

from ._days import month_days
from ._parse import Fields
from ._zone import GAP, OVERLAP, classify, is_fixed

MINUTE = timedelta(minutes=1)
# Python tzinfo offsets are strictly less than 24 hours, so an instant and its wall time are never further apart.
# A wall time up to 24 h before `after` can still have an instant after it (the second pass of an overlap), so the
# scan starts there.
SLACK = timedelta(hours=24)
WALL_MIN = datetime(1, 1, 1)
WALL_MAX = datetime(9999, 12, 31, 23, 59)


class _Sorted:
    """Sorted tuples of the plain fields, for bisect."""

    def __init__(self, f: Fields):
        self.f = f
        self.minutes = tuple(sorted(f.minutes))
        self.hours = tuple(sorted(f.hours))
        self.months = tuple(sorted(f.months))
        self._cache = {}

    def days(self, year: int, month: int) -> tuple:
        key = (year, month)
        got = self._cache.get(key)
        if got is None:
            if len(self._cache) > 512:
                self._cache.clear()
            got = self._cache[key] = month_days(self.f, year, month)
        return got


def _first_at_or_after(seq, x):
    i = bisect_left(seq, x)
    return seq[i] if i < len(seq) else None


def _last_at_or_before(seq, x):
    i = bisect_right(seq, x)
    return seq[i - 1] if i else None


def next_wall(s: _Sorted, w: datetime):
    """Smallest matching wall minute >= w (its seconds are ignored), or None past year 9999."""
    y, mo, d, h, mi = w.year, w.month, w.day, w.hour, w.minute
    while y <= 9999:
        m2 = _first_at_or_after(s.months, mo)
        if m2 is None:
            y, mo, d, h, mi = y + 1, 1, 1, 0, 0
            continue
        if m2 != mo:
            mo, d, h, mi = m2, 1, 0, 0
        d2 = _first_at_or_after(s.days(y, mo), d)
        if d2 is None:
            mo, d, h, mi = mo + 1, 1, 0, 0  # month 13: the month lookup finds nothing and moves to the next year
            continue
        if d2 != d:
            d, h, mi = d2, 0, 0
        h2 = _first_at_or_after(s.hours, h)
        if h2 is None:
            d, h, mi = d + 1, 0, 0  # may run past the month end: the day lookup then moves to the next month
            continue
        if h2 != h:
            h, mi = h2, 0
        m3 = _first_at_or_after(s.minutes, mi)
        if m3 is None:
            h, mi = h + 1, 0  # hour 24: the hour lookup finds nothing and moves to the next day
            continue
        return datetime(y, mo, d, h, m3)
    return None


LAST = (12, 31, 23, 59)  # month, day, hour, minute: the lookups below take the largest value at or below these


def prev_wall(s: _Sorted, w: datetime):
    """Largest matching wall minute <= w (its seconds are ignored), or None before year 1."""
    y, mo, d, h, mi = w.year, w.month, w.day, w.hour, w.minute
    while y >= 1:
        m2 = _last_at_or_before(s.months, mo)
        if m2 is None:
            y, (mo, d, h, mi) = y - 1, LAST
            continue
        if m2 != mo:
            mo, (d, h, mi) = m2, LAST[1:]
        d2 = _last_at_or_before(s.days(y, mo), d)
        if d2 is None:
            mo, (d, h, mi) = mo - 1, LAST[1:]  # month 0: the month lookup finds nothing and moves to the previous year
            continue
        if d2 != d:
            d, (h, mi) = d2, LAST[2:]
        h2 = _last_at_or_before(s.hours, h)
        if h2 is None:
            d, (h, mi) = d - 1, LAST[2:]  # day 0: the day lookup finds nothing and moves to the previous month
            continue
        if h2 != h:
            h, mi = h2, LAST[3]
        m3 = _last_at_or_before(s.minutes, mi)
        if m3 is None:
            h, mi = h - 1, LAST[3]  # hour -1: the hour lookup finds nothing and moves to the previous day
            continue
        return datetime(y, mo, d, h, m3)
    return None


def _classified(wall, tz, gap: str, overlap: str):
    """(all instants of this wall time, the ones the policy fires at). All instants give the ordering bounds."""
    try:
        kind, inst = classify(wall, tz)
    except OverflowError:  # an instant before year 1 or after year 9999
        return (), ()
    if kind == GAP:
        return inst, (inst if gap == "shift" else ())
    if kind == OVERLAP and overlap == "first":
        return inst, inst[:1]
    return inst, inst


def _start(t: datetime, delta: timedelta, limit: datetime) -> datetime:
    try:
        return t + delta  # next_wall and prev_wall read it to the minute; its seconds are ignored
    except OverflowError:
        return limit


# Ordering argument used by both directions (see SPEC T4 and README "How it works"):
# every wall time w has instants L(w) <= U(w) (one instant, the two passes of an overlap, or the first instant after
# a gap). For w < w2, L(w) <= L(w2) and U(w) <= U(w2), and every instant of any w2 > w is >= L(w).
# So after generating wall w in ascending order, heap items <= L(w) can never be beaten by a later wall: emit them.
# Descending is the mirror with U(w).


def iter_after(s: _Sorted, tz, after: datetime, gap: str, overlap: str):
    """Fire instants (naive UTC) strictly after the naive UTC instant `after`, in increasing order."""
    if is_fixed(tz):
        w = _start(after, tz.utcoffset(None), WALL_MIN if tz.utcoffset(None) < timedelta(0) else WALL_MAX)
    else:
        w = _start(after, -SLACK, WALL_MIN)  # wall = instant + offset and |offset| < 24 h
    heap, last = [], None
    while True:
        wall = next_wall(s, w)
        if wall is None:
            break
        bounds, fire = _classified(wall, tz, gap, overlap)
        for inst in fire:
            if inst > after:
                heapq.heappush(heap, inst)
        if bounds:
            low = bounds[0]
            while heap and heap[0] <= low:
                inst = heapq.heappop(heap)
                if last is None or inst > last:
                    last = inst
                    yield inst
        if wall >= WALL_MAX:
            break
        w = wall + MINUTE
    while heap:
        inst = heapq.heappop(heap)
        if last is None or inst > last:
            last = inst
            yield inst


# iter_before keeps `LATEST_FIRST - instant` in its heap: the later the instant, the smaller the key, so heapq (a
# min-heap) gives the latest instant first, and `LATEST_FIRST - key` gives the instant back.
LATEST_FIRST = datetime.min


def iter_before(s: _Sorted, tz, before: datetime, gap: str, overlap: str):
    """Fire instants (naive UTC) strictly before the naive UTC instant `before`, in decreasing order."""
    if is_fixed(tz):
        w = _start(before, tz.utcoffset(None), WALL_MAX if tz.utcoffset(None) > timedelta(0) else WALL_MIN)
    else:
        w = _start(before, SLACK, WALL_MAX)
    heap, last = [], None
    while True:
        wall = prev_wall(s, w)
        if wall is None:
            break
        bounds, fire = _classified(wall, tz, gap, overlap)
        for inst in fire:
            if inst < before:
                heapq.heappush(heap, LATEST_FIRST - inst)
        if bounds:
            high = bounds[-1]
            while heap and LATEST_FIRST - heap[0] >= high:
                inst = LATEST_FIRST - heapq.heappop(heap)
                if last is None or inst < last:
                    last = inst
                    yield inst
        if wall <= WALL_MIN:
            break
        w = wall - MINUTE
    while heap:
        inst = LATEST_FIRST - heapq.heappop(heap)
        if last is None or inst < last:
            last = inst
            yield inst
