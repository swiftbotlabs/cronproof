"""The public Cron object: a parsed expression plus a time zone and a DST policy."""

from __future__ import annotations

from datetime import datetime, tzinfo
from itertools import islice

from ._days import can_ever_fire, month_days
from ._parse import Fields, canonical, parse_fields
from ._search import _Sorted, iter_after, iter_before
from ._zone import get_zone, to_aware, to_instant, zone_name

GAP_POLICIES = ("shift", "skip")
OVERLAP_POLICIES = ("first", "all")


class Cron:
    """A cron schedule in one time zone.

    >>> from datetime import datetime, timezone
    >>> c = Cron("30 2 * * *", tz="America/New_York")
    >>> c.next(datetime(2027, 3, 13, 12, 0, tzinfo=timezone.utc)).isoformat()   # 02:30 does not exist that night
    '2027-03-14T03:00:00-04:00'
    """

    __slots__ = ("expression", "fields", "tz", "gap", "overlap", "_sorted", "_possible")

    def __init__(self, expression: str, tz: str | tzinfo | None = None, gap: str = "shift", overlap: str = "first"):
        if gap not in GAP_POLICIES:
            raise ValueError(f"gap must be one of {GAP_POLICIES}, not {gap!r}")
        if overlap not in OVERLAP_POLICIES:
            raise ValueError(f"overlap must be one of {OVERLAP_POLICIES}, not {overlap!r}")
        self.fields: Fields = parse_fields(expression)
        self.expression = expression
        self.tz = get_zone(tz)
        self.gap = gap
        self.overlap = overlap
        self._sorted = _Sorted(self.fields)
        self._possible = can_ever_fire(self.fields)

    # ---- identity ----

    def __str__(self) -> str:
        return canonical(self.fields)

    def __repr__(self) -> str:
        return f"Cron({str(self)!r}, tz={zone_name(self.tz)!r}, gap={self.gap!r}, overlap={self.overlap!r})"

    def __eq__(self, other) -> bool:
        if not isinstance(other, Cron):
            return NotImplemented
        return (self.fields, zone_name(self.tz), self.gap, self.overlap) == (
            other.fields, zone_name(other.tz), other.gap, other.overlap)

    def __hash__(self) -> int:
        return hash((self.fields, zone_name(self.tz), self.gap, self.overlap))

    # ---- matching ----

    @property
    def can_fire(self) -> bool:
        """False when no date can ever match (N4), for example `0 0 30 2 *`."""
        return self._possible

    def matches(self, wall: datetime) -> bool:
        """Does this naive wall-clock time (seconds ignored) match the expression? Says nothing about DST."""
        if wall.tzinfo is not None:
            raise ValueError("matches() takes a naive wall-clock time; use next()/prev() for instants")
        f = self.fields
        return (wall.minute in f.minutes and wall.hour in f.hours
                and wall.day in month_days(f, wall.year, wall.month))

    # ---- searching ----

    def iter(self, start: datetime, reverse: bool = False):
        """Fire times strictly after `start` (or strictly before it with reverse=True), as aware datetimes."""
        t = to_instant(start)  # checked here, not on first iteration, so a naive datetime fails at once (N2)
        return self._gen(t, reverse)

    def _gen(self, t: datetime, reverse: bool):
        if not self._possible:
            return
        gen = (iter_before if reverse else iter_after)(self._sorted, self.tz, t, self.gap, self.overlap)
        for inst in gen:
            try:
                yield to_aware(inst, self.tz)
            except OverflowError:  # the instant exists but its local date is outside years 1..9999
                return

    def next(self, after: datetime):
        """First fire time strictly after `after`, or None (N1, N4)."""
        return next(self.iter(after), None)

    def prev(self, before: datetime):
        """Last fire time strictly before `before`, or None (N1, N4)."""
        return next(self.iter(before, reverse=True), None)

    def take(self, start: datetime, n: int, reverse: bool = False) -> list:
        return list(islice(self.iter(start, reverse), n))
