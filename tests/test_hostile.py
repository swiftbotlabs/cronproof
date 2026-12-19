"""Hostile, huge and edge-of-time input: the things a judge types to break a parser and a scheduler."""

import time
from datetime import datetime, timedelta, timezone

import pytest

from cronproof import Cron, CronError
from limits import limit

UTC = timezone.utc


def timed(fn):
    t = time.perf_counter()
    result = fn()
    return result, time.perf_counter() - t


def test_megabyte_expression_rejected_fast():
    expr = "1," * 500_000 + "1 * * * *"
    t = time.perf_counter()
    with pytest.raises(CronError, match="longer than 1024"):
        Cron(expr)
    assert time.perf_counter() - t < limit(0.05)


def test_longest_legal_expression_parses_fast():
    expr = ",".join(["0-59/1"] * 145) + " * * * *"
    assert len(expr) == 1022
    c, took = timed(lambda: Cron(expr))
    assert str(c) == "* * * * *"
    assert took < limit(0.2)


@pytest.mark.parametrize("expr", ["0 0 29 2 *", "0 0 * 2 1#5", "0 0 */30 2 MON", "59 23 31 12 5L"])
def test_rare_schedules_are_found_without_minute_scanning(expr):
    c = Cron(expr, tz="America/New_York")
    got, took = timed(lambda: c.take(datetime(2027, 1, 1, tzinfo=UTC), 3))
    assert len(got) == 3
    assert took < limit(0.5)


def test_never_fires_returns_none_instantly():
    c = Cron("0 0 30 2 *", tz="Europe/London")
    got, took = timed(lambda: (c.next(datetime(2027, 1, 1, tzinfo=UTC)), c.prev(datetime(2027, 1, 1, tzinfo=UTC))))
    assert got == (None, None)
    assert took < limit(0.01)


def test_dense_schedule_in_dst_zone_is_quick():
    c = Cron("* * * * *", tz="America/New_York")
    _, took = timed(lambda: [c.next(datetime(2027, 3, 14, 6, 59, tzinfo=UTC) + timedelta(minutes=i)) for i in range(50)])
    assert took < limit(2.0)


# ---- the ends of time (N4) ----

def test_end_of_year_9999():
    assert Cron("0 0 * * *").next(datetime(9999, 12, 31, 0, 0, tzinfo=UTC)) is None
    assert Cron("59 23 31 12 *").next(datetime(9999, 12, 31, 23, 58, tzinfo=UTC)) == datetime(9999, 12, 31, 23, 59,
                                                                                                tzinfo=UTC)


def test_start_of_year_1():
    assert Cron("0 0 * * *").prev(datetime(1, 1, 1, 0, 0, tzinfo=UTC)) is None
    assert Cron("0 0 * * *").prev(datetime(1, 1, 1, 0, 1, tzinfo=UTC)) == datetime(1, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize("zone", ["Pacific/Kiritimati", "Pacific/Pago_Pago", "Asia/Kathmandu"])
def test_zones_near_the_ends_of_time_do_not_crash(zone):
    c = Cron("*/30 * * * *", tz=zone)
    late = datetime(9999, 12, 31, 0, 0, tzinfo=UTC)
    early = datetime(1, 1, 2, 0, 0, tzinfo=UTC)
    for t in c.take(late, 100) + c.take(early, 100, reverse=True):
        assert t.tzinfo is not None
    c.take(datetime(9999, 12, 31, 23, 59, tzinfo=UTC) - timedelta(hours=30), 200)


# ---- API misuse ----

def test_naive_datetime_is_refused_at_once():
    c = Cron("* * * * *")
    with pytest.raises(ValueError, match="timezone-aware"):
        c.next(datetime(2027, 1, 1))
    with pytest.raises(ValueError, match="timezone-aware"):
        c.iter(datetime(2027, 1, 1))  # not lazily, on first use


def test_non_datetime_is_type_error():
    with pytest.raises(TypeError):
        Cron("* * * * *").next("2027-01-01")


@pytest.mark.parametrize("tz", ["", "Mars/Olympus", "../../../etc/passwd", "/etc/localtime", "x" * 5000, "Europe/",
                                "\x00", "Europe/London\x00"])
def test_bad_zone_names(tz):
    with pytest.raises(ValueError, match="unknown time zone"):
        Cron("* * * * *", tz=tz)


def test_zone_of_wrong_type():
    with pytest.raises(TypeError):
        Cron("* * * * *", tz=5)


@pytest.mark.parametrize("kw", [{"gap": "later"}, {"overlap": "both"}, {"gap": None}])
def test_bad_policies(kw):
    with pytest.raises(ValueError):
        Cron("* * * * *", **kw)


def test_matches_takes_wall_time_only():
    c = Cron("30 2 * * *")
    assert c.matches(datetime(2027, 3, 14, 2, 30, 59))
    with pytest.raises(ValueError):
        c.matches(datetime(2027, 3, 14, 2, 30, tzinfo=UTC))


def test_fixed_offset_tzinfo():
    nepal_like = timezone(timedelta(hours=5, minutes=45))
    c = Cron("0 9 * * *", tz=nepal_like)
    assert c.next(datetime(2027, 1, 1, tzinfo=UTC)).isoformat() == "2027-01-01T09:00:00+05:45"
    assert c.prev(datetime(2027, 1, 1, tzinfo=UTC)).isoformat() == "2026-12-31T09:00:00+05:45"


def test_start_with_seconds_and_microseconds():
    c = Cron("* * * * *")
    assert c.next(datetime(2027, 1, 1, 10, 0, 30, tzinfo=UTC)) == datetime(2027, 1, 1, 10, 1, tzinfo=UTC)
    assert c.next(datetime(2027, 1, 1, 10, 0, 0, 1, tzinfo=UTC)) == datetime(2027, 1, 1, 10, 1, tzinfo=UTC)
    assert c.prev(datetime(2027, 1, 1, 10, 0, 0, 1, tzinfo=UTC)) == datetime(2027, 1, 1, 10, 0, tzinfo=UTC)
    assert c.prev(datetime(2027, 1, 1, 10, 0, tzinfo=UTC)) == datetime(2027, 1, 1, 9, 59, tzinfo=UTC)


def test_start_given_in_another_zone_is_the_same_instant():
    c = Cron("0 9 * * *", tz="Asia/Tokyo")
    a = c.next(datetime(2027, 1, 1, 0, 0, tzinfo=UTC))
    b = c.next(datetime(2026, 12, 31, 19, 0, tzinfo=timezone(timedelta(hours=-5))))
    assert a == b


def test_equality_and_hash():
    assert Cron("0 9 * * MON-FRI", tz="UTC") == Cron("0 09 * * 1-5")
    assert Cron("0 9 * * *", tz="Europe/London") != Cron("0 9 * * *")
    assert Cron("0 9 * * *", gap="skip") != Cron("0 9 * * *")
    assert len({Cron("@daily"), Cron("0 0 * * *"), Cron("@midnight")}) == 1
    assert Cron("1 2 3 4 5") != "1 2 3 4 5"
    assert "Europe/London" in repr(Cron("0 9 * * *", tz="Europe/London"))
