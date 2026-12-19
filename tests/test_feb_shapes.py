"""February is the only month whose length changes, so some schedules run only in 28-day or only in 29-day
Februaries (N4: the never-fires check must try both lengths)."""

from datetime import datetime, timezone

from cronproof import Cron
from cronproof import certify as cert

UTC = timezone.utc


def test_n4_needs_a_28_day_february():
    """Days 1 and 22 (`*/21` starts with `*`, so AND), and the last Friday. The 22nd is the last Friday only when
    there is no 29th: in a leap year the 29th has the same weekday as the 22nd."""
    start = datetime(2026, 1, 1, tzinfo=UTC)
    runs = Cron("0 0 */21 2 5L").take(start, 3)
    assert [t.date().isoformat() for t in runs] == ["2030-02-22", "2041-02-22", "2047-02-22"]
    assert cert.certify("0 0 */21 2 5L", "UTC", "shift", "first", start, runs, "next", 3).runs == 3


def test_n4_needs_a_29_day_february():
    """The counterpart, across a century year that is not a leap year (D6: 2100 has no 29 February)."""
    runs = Cron("0 0 29 2 *").take(datetime(2097, 1, 1, tzinfo=UTC), 2)
    assert [t.date().isoformat() for t in runs] == ["2104-02-29", "2108-02-29"]
