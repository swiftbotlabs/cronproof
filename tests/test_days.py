"""Day rules D1-D6 and the never-fires check N4. Dates are checked against a printed calendar, by hand."""

from datetime import datetime, timezone

import pytest

from cronproof import Cron
from cronproof._days import can_ever_fire, year_types_without_fire

UTC = timezone.utc


def days(expr, year, month):
    c = Cron(expr)
    return [d for d in range(1, 32) if _valid(year, month, d) and c.matches(datetime(year, month, d, 0, 0))]


def _valid(y, m, d):
    try:
        datetime(y, m, d)
        return True
    except ValueError:
        return False


# December 2026: Tue 1, so Mondays are 7, 14, 21, 28 and Fridays 4, 11, 18, 25.

def test_d2_or_rule_when_both_restricted():
    assert days("0 0 1,15 * MON", 2026, 12) == [1, 7, 14, 15, 21, 28]


def test_d3_and_rule_when_dom_is_star():
    assert days("0 0 * * MON", 2026, 12) == [7, 14, 21, 28]


def test_d3_and_rule_when_dow_is_star():
    assert days("0 0 1,15 * *", 2026, 12) == [1, 15]


def test_d1_starred_step_counts_as_star_so_and_applies():
    # */2 is days 1,3,5,...: unrestricted by D1, so only odd days that are also Mondays.
    assert days("0 0 */2 * MON", 2026, 12) == [7, 21]


def test_d1_question_mark_is_star():
    assert days("0 0 ? * MON", 2026, 12) == [7, 14, 21, 28]


def test_d1_full_range_is_not_star():
    # 1-31 matches every day and is restricted, so OR: every day.
    assert days("0 0 1-31 * MON", 2026, 12) == list(range(1, 32))


def test_d4_last_day_of_month():
    assert days("0 0 L * *", 2026, 12) == [31]
    assert days("0 0 L * *", 2027, 2) == [28]
    assert days("0 0 L * *", 2028, 2) == [29]
    assert days("0 0 L * *", 2027, 4) == [30]


def test_d4_last_with_or_rule():
    assert days("0 0 L * FRI", 2026, 12) == [4, 11, 18, 25, 31]


def test_d5_nth_and_last_weekday():
    assert days("0 0 * * 1#1", 2026, 12) == [7]
    assert days("0 0 * * 1#4", 2026, 12) == [28]
    assert days("0 0 * * 1#5", 2026, 12) == []          # December 2026 has four Mondays
    assert days("0 0 * * 2#5", 2026, 12) == [29]        # and five Tuesdays
    assert days("0 0 * * 5L", 2026, 12) == [25]
    assert days("0 0 * * 0L,6L", 2026, 12) == [26, 27]
    assert days("0 0 * * 4L", 2026, 12) == [31]          # the last Thursday is the last day of the month
    assert days("0 0 * * 2#1", 2026, 12) == [1]          # the first Tuesday is the first day of the month


def test_d5_nth_counts_as_restricted_dow():
    # 1#1 is restricted, DOM 15 is restricted: OR.
    assert days("0 0 15 * 1#1", 2026, 12) == [7, 15]


def test_d6_gregorian_leap_years():
    assert days("0 0 29 2 *", 2000, 2) == [29]
    assert days("0 0 29 2 *", 2100, 2) == []
    assert days("0 0 29 2 *", 2024, 2) == [29]
    assert days("0 0 29 2 *", 1900, 2) == []


def test_d6_leap_day_runs_are_eight_years_apart_around_2100():
    c = Cron("0 0 29 2 *")
    got = [t.year for t in c.take(datetime(2090, 1, 1, tzinfo=UTC), 4)]
    assert got == [2092, 2096, 2104, 2108]


@pytest.mark.parametrize("expr", ["0 0 30 2 *", "0 0 31 2 *", "0 0 31 4,6,9,11 *", "0 0 30,31 2 *"])
def test_n4_never_fires_detected_without_searching(expr):
    c = Cron(expr)
    assert c.can_fire is False
    assert c.next(datetime(2027, 1, 1, tzinfo=UTC)) is None
    assert c.prev(datetime(2027, 1, 1, tzinfo=UTC)) is None


def test_n4_starred_step_with_weekday_can_fire():
    # */30 is days 1 and 31 and the AND rule applies (D1); Feb 1 is sometimes a Monday, so this fires.
    assert can_ever_fire(Cron("0 0 */30 2 MON").fields)


def test_n4_fifth_weekday_in_february_only_in_leap_years():
    c = Cron("0 0 * 2 1#5")  # a fifth Monday in February needs Feb 1 = Monday in a leap year
    assert c.can_fire
    got = [t.date().isoformat() for t in c.take(datetime(2000, 1, 1, tzinfo=UTC), 3)]
    assert got == ["2016-02-29", "2044-02-29", "2072-02-29"]


def test_year_types_every_year_vs_not():
    assert year_types_without_fire(Cron("0 0 1 * *").fields) == []
    assert len(year_types_without_fire(Cron("0 0 29 2 *").fields)) == 7       # all 7 non-leap year types
    assert len(year_types_without_fire(Cron("0 0 13 * 5").fields)) == 0      # OR rule: every Friday
    # 1#5 in February: only leap years that start on a Friday (so Feb 1 is a Monday) have a fifth February Monday
    assert len(year_types_without_fire(Cron("0 0 * 2 1#5").fields)) == 13


# ---- year types (check's "rare" warning), worked out by hand ----
# A year is (leap?, cron weekday of 1 January). March 1 falls 59 days (60 in a leap year) after 1 January, so its
# weekday is jan1 + 3 (jan1 + 4 in a leap year), mod 7. A 31-day month has five Mondays when it starts on Saturday,
# Sunday or Monday (cron 6, 0, 1).

def test_year_types_every_year():
    assert year_types_without_fire(Cron("0 0 1 1 *").fields) == []       # January only: still every year
    assert year_types_without_fire(Cron("0 0 31 12 *").fields) == []


def test_year_types_leap_day_misses_every_common_year():
    assert year_types_without_fire(Cron("0 0 29 2 *").fields) == [(False, j) for j in range(7)]


def test_year_types_fifth_monday_of_january():
    missing = [(leap, j) for leap in (False, True) for j in (2, 3, 4, 5)]  # needs 1 January on Sat, Sun or Mon
    assert year_types_without_fire(Cron("0 0 * 1 1#5").fields) == missing


def test_year_types_fifth_monday_of_march_depends_on_leap_years():
    # common year: March 1 = jan1 + 3 in {6, 0, 1} -> jan1 in {3, 4, 5}; leap year: jan1 + 4 -> jan1 in {2, 3, 4}
    expected = [(False, 0), (False, 1), (False, 2), (False, 6), (True, 0), (True, 1), (True, 5), (True, 6)]
    assert year_types_without_fire(Cron("0 0 * 3 1#5").fields) == expected
