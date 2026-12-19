"""Turn wall-clock minutes into real instants in one time zone (SPEC rules T1-T5).

Instants are handled as naive UTC datetimes inside the engine and turned into aware ones only at the edge.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

UTC = timezone.utc
ONE_SECOND = timedelta(seconds=1)

NORMAL, GAP, OVERLAP = "normal", "gap", "overlap"


def get_zone(tz) -> tzinfo:
    """Accept an IANA name, a tzinfo, or None (UTC)."""
    if tz is None:
        return UTC
    if isinstance(tz, tzinfo):
        return tz
    if not isinstance(tz, str):
        raise TypeError(f"tz must be a zone name or a tzinfo, not {type(tz).__name__}")
    if tz.upper() == "UTC":
        return UTC
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError, OSError, IsADirectoryError):
        # ZoneInfo raises ValueError for paths like '../x' and OSError for some odd names
        raise ValueError(f"unknown time zone {tz!r}") from None


def zone_name(tz: tzinfo) -> str:
    return str(tz)  # a ZoneInfo prints its key ("Europe/London"), timezone.utc prints "UTC"


def is_fixed(tz: tzinfo) -> bool:
    return isinstance(tz, timezone)


def to_wall(instant: datetime, tz: tzinfo) -> datetime:
    """Naive UTC instant -> naive local wall time (its fold is meaningless: naive times compare without it)."""
    return instant.replace(tzinfo=UTC).astimezone(tz).replace(tzinfo=None)


def _first_true(lo: datetime, hi: datetime, past) -> datetime:
    """The first whole second in (lo, hi] at which past() holds, given that it fails at lo, holds at hi and, once it
    holds, keeps holding. lo and hi are whole seconds (zone offsets are whole seconds)."""
    while hi - lo > ONE_SECOND:
        mid = lo + (hi - lo) // 2 // ONE_SECOND * ONE_SECOND
        if past(mid):
            hi = mid
        else:
            lo = mid
    return hi


def classify(wall: datetime, tz: tzinfo):
    """Return (kind, instants) for a naive wall-clock time in whole seconds (a fraction still gets the right kind).

    normal:  one instant (T1)
    overlap: two instants, earlier first (T3)
    gap:     one instant, the first instant after the gap (T2)
    """
    off0 = wall.replace(tzinfo=tz, fold=0).utcoffset()
    off1 = wall.replace(tzinfo=tz, fold=1).utcoffset()
    if off0 == off1:
        return NORMAL, (wall - off0,)
    a, b = sorted((wall - off0, wall - off1))
    if to_wall(a, tz) == wall:  # then b reads as `wall` too: in a gap neither reading does
        return OVERLAP, (a, b)
    # Gap: a is before the transition and reads earlier than `wall`, b is after it and reads later. The first
    # instant after the gap is the first second whose wall time is past `wall` (some transitions are not on whole
    # minutes).
    hi = _first_true(a, b, lambda t: to_wall(t, tz) > wall)
    return GAP, (hi,)


def to_aware(instant: datetime, tz: tzinfo) -> datetime:
    """Naive UTC instant -> aware datetime in tz (astimezone sets fold for the second pass of an overlap, N3)."""
    return instant.replace(tzinfo=UTC).astimezone(tz)


def to_instant(t: datetime) -> datetime:
    """Aware datetime -> naive UTC instant. Naive input is an error (N2)."""
    if not isinstance(t, datetime):
        raise TypeError(f"expected a datetime, not {type(t).__name__}")
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware (naive times have no single instant)")
    return t.astimezone(UTC).replace(tzinfo=None)


def transitions(tz: tzinfo, start: datetime, end: datetime, probe: timedelta = timedelta(hours=1)):
    """Offset changes of `tz` between two naive UTC instants (whole seconds): [(instant, offset_before, offset_after)].

    Probes every hour and bisects to the second, so an offset that lasted less than an hour would be missed. Used
    only for the `check` report; next() and prev() do not depend on it.
    """
    out = []
    t = start
    off = to_aware(t, tz).utcoffset()
    while t < end:
        nxt = min(t + probe, end)
        off2 = to_aware(nxt, tz).utcoffset()
        if off2 != off:
            out.append((_first_true(t, nxt, lambda u: to_aware(u, tz).utcoffset() != off), off, off2))
        t, off = nxt, off2
    return out
