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
    return getattr(tz, "key", None) or str(tz)


def is_fixed(tz: tzinfo) -> bool:
    return isinstance(tz, timezone)


def to_wall(instant: datetime, tz: tzinfo) -> datetime:
    """Naive UTC instant -> naive local wall time."""
    return instant.replace(tzinfo=UTC).astimezone(tz).replace(tzinfo=None, fold=0)


def classify(wall: datetime, tz: tzinfo):
    """Return (kind, instants) for a naive wall-clock time.

    normal:  one instant (T1)
    overlap: two instants, earlier first (T3)
    gap:     one instant, the first instant after the gap (T2)
    """
    if is_fixed(tz):
        return NORMAL, (wall - tz.utcoffset(None),)
    off0 = wall.replace(tzinfo=tz, fold=0).utcoffset()
    off1 = wall.replace(tzinfo=tz, fold=1).utcoffset()
    if off0 == off1:
        return NORMAL, (wall - off0,)
    a, b = sorted((wall - off0, wall - off1))
    if to_wall(a, tz) == wall and to_wall(b, tz) == wall:
        return OVERLAP, (a, b)
    # Gap: walls before the transition are < wall, walls after it are > wall. Binary search the first instant
    # whose wall time is past `wall`, to the second (transitions in some zones are not on whole minutes).
    lo, hi = a, b
    if to_wall(lo, tz) > wall or to_wall(hi, tz) <= wall:  # pragma: no cover - would mean tzdata is inconsistent
        raise ValueError(f"cannot place {wall} in {zone_name(tz)}")
    while hi - lo > ONE_SECOND:
        mid = lo + (hi - lo) // 2
        mid = mid.replace(microsecond=0)
        if mid <= lo:
            mid = lo + ONE_SECOND
        if to_wall(mid, tz) > wall:
            hi = mid
        else:
            lo = mid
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
    """Offset changes of `tz` between two naive UTC instants: [(instant, offset_before, offset_after)].

    Probes every hour and bisects to the second, so an offset that lasted less than an hour would be missed. Used
    only for the `check` report; next() and prev() do not depend on it.
    """
    if is_fixed(tz):
        return []
    out = []
    t = start
    off = to_aware(t, tz).utcoffset()
    while t < end:
        nxt = min(t + probe, end)
        off2 = to_aware(nxt, tz).utcoffset()
        if off2 != off:
            lo, hi = t, nxt
            while hi - lo > ONE_SECOND:
                mid = (lo + (hi - lo) / 2).replace(microsecond=0)
                if mid <= lo:
                    mid = lo + ONE_SECOND
                if to_aware(mid, tz).utcoffset() == off:
                    lo = mid
                else:
                    hi = mid
            out.append((hi, off, off2))
        t, off = nxt, off2
    return out
