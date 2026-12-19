"""The library surface around the engine: the Cron object's identity, its errors, zone handling (P1, N2, N3, T1-T3).
Messages are part of the interface, so they are pinned."""

from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

import pytest

from cronproof import Cron, parse
from cronproof._zone import GAP, NORMAL, OVERLAP, classify, get_zone, to_instant, transitions, zone_name

UTC = timezone.utc
NY = ZoneInfo("America/New_York")


def test_repr_eq_hash():
    c = Cron("0 0 * * 0", tz="Europe/London", overlap="all")
    assert repr(c) == "Cron('0 0 * * 0', tz='Europe/London', gap='shift', overlap='all')"
    assert repr(Cron("@daily")) == "Cron('0 0 * * *', tz='UTC', gap='shift', overlap='first')"
    assert c == Cron("0 0 * * SUN", tz="Europe/London", overlap="all") == parse("0 0 * * 7", "Europe/London",
                                                                                 overlap="all")
    assert hash(c) == hash(Cron("0 0 * * SUN", tz="Europe/London", overlap="all"))
    others = [Cron("0 0 * * 0", tz="Europe/Paris", overlap="all"), Cron("0 0 * * 0", tz="Europe/London"),
              Cron("0 0 * * 0", tz="Europe/London", gap="skip", overlap="all"), Cron("0 0 * * 1", tz="Europe/London")]
    for other in others:
        assert c != other and hash(c) != hash(other)  # different tuples of strings: a collision would be a fluke
    assert c != "0 0 * * 0" and len({c, others[0], Cron("0 0 * * 7", tz="Europe/London", overlap="all")}) == 2


def test_matches_takes_a_naive_wall_time():
    with pytest.raises(ValueError) as e:
        Cron("* * * * *").matches(datetime(2027, 1, 1, tzinfo=UTC))
    assert str(e.value) == "matches() takes a naive wall-clock time; use next()/prev() for instants"


def test_policy_errors_name_the_choices():
    with pytest.raises(ValueError) as e:
        Cron("* * * * *", gap="later")
    assert str(e.value) == "gap must be one of ('shift', 'skip'), not 'later'"
    with pytest.raises(ValueError) as e:
        Cron("* * * * *", overlap="both")
    assert str(e.value) == "overlap must be one of ('first', 'all'), not 'both'"


def test_get_zone():
    assert get_zone(None) is UTC and get_zone("UTC") is UTC and get_zone("utc") is UTC and get_zone("Utc") is UTC
    assert get_zone(NY) is NY and get_zone("Asia/Kolkata") == ZoneInfo("Asia/Kolkata")
    with pytest.raises(TypeError) as e:
        get_zone(5)
    assert str(e.value) == "tz must be a zone name or a tzinfo, not int"
    with pytest.raises(ValueError) as e:
        get_zone("Mars/Olympus")
    assert str(e.value) == "unknown time zone 'Mars/Olympus'"


def test_zone_name():
    assert zone_name(UTC) == "UTC" and zone_name(NY) == "America/New_York"
    assert zone_name(timezone(timedelta(hours=5, minutes=30))) == "UTC+05:30"


def test_to_instant_errors():
    with pytest.raises(TypeError) as e:
        to_instant("2027-01-01")
    assert str(e.value) == "expected a datetime, not str"
    with pytest.raises(ValueError) as e:
        to_instant(datetime(2027, 1, 1))
    assert str(e.value) == "datetime must be timezone-aware (naive times have no single instant)"

    class NoOffset(tzinfo):  # a tzinfo that does not know its offset: still no single instant
        def utcoffset(self, dt):
            return None

    with pytest.raises(ValueError):
        to_instant(datetime(2027, 1, 1, tzinfo=NoOffset()))
    with pytest.raises(ValueError):
        Cron("* * * * *").next(datetime(2027, 1, 1, tzinfo=NoOffset()))


def test_classify_reads_every_kind_of_minute():
    assert classify(datetime(2027, 1, 1, 12), NY) == (NORMAL, (datetime(2027, 1, 1, 17),))
    assert classify(datetime(2027, 1, 1, 12), UTC) == (NORMAL, (datetime(2027, 1, 1, 12),))
    assert classify(datetime(2027, 11, 7, 1, 30), NY) == (OVERLAP, (datetime(2027, 11, 7, 5, 30),
                                                                     datetime(2027, 11, 7, 6, 30)))
    assert classify(datetime(2027, 11, 7, 1, 30, fold=1), NY) == classify(datetime(2027, 11, 7, 1, 30), NY)
    assert classify(datetime(2027, 3, 14, 2, 30), NY) == (GAP, (datetime(2027, 3, 14, 7, 0),))
    # Liberia in 1972 moved from UTC-0:44:30 to UTC: the gap ends on a whole second, not a whole minute
    monrovia = ZoneInfo("Africa/Monrovia")
    kind, (end,) = classify(datetime(1972, 1, 7, 0, 15), monrovia)
    assert kind == GAP and end == datetime(1972, 1, 7, 0, 44, 30)


def test_transitions_bisect_to_the_second():
    got = transitions(NY, datetime(2027, 3, 14), datetime(2027, 3, 15))
    assert got == [(datetime(2027, 3, 14, 7), timedelta(hours=-5), timedelta(hours=-4))]
    assert transitions(UTC, datetime(2027, 1, 1), datetime(2029, 1, 1)) == []
    monrovia = transitions(ZoneInfo("Africa/Monrovia"), datetime(1972, 1, 6), datetime(1972, 1, 8))
    assert monrovia == [(datetime(1972, 1, 7, 0, 44, 30), timedelta(minutes=-44, seconds=-30), timedelta(0))]


def test_parse_is_cron_with_the_same_defaults():
    assert parse("@daily") == Cron("0 0 * * *") and repr(parse("@daily")).endswith("gap='shift', overlap='first')")
    assert parse("@daily", "Europe/Paris", gap="skip") == Cron("0 0 * * *", tz="Europe/Paris", gap="skip")
