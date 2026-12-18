"""DST rules T1-T5 on real zones. Each expected time is worked out from the zone's published rules, by hand.

Every case is also re-checked against the brute-force oracle, so a wrong hand calculation fails loudly too.
"""

from datetime import datetime, timedelta, timezone

import pytest

from cronproof import Cron
from oracle import fires_between

UTC = timezone.utc


def iso(ts):
    return [t.isoformat() for t in ts]


def check_against_oracle(c, start, n):
    got = c.take(start, n)
    # Arithmetic on aware datetimes in a DST zone works on wall time and drops `fold`: do it in UTC.
    end = got[-1].astimezone(UTC) + timedelta(minutes=1)
    want = fires_between(c.fields, c.tz, start, end, c.gap, c.overlap)
    assert [t.astimezone(UTC) for t in got] == want


CASES = [
    # (rule, expression, zone, start UTC, policy, expected fires)
    ("T2 shift: 02:30 does not exist in New York on 2027-03-14, fires at 03:00 EDT",
     "30 2 * * *", "America/New_York", datetime(2027, 3, 13, 12), {},
     ["2027-03-14T03:00:00-04:00", "2027-03-15T02:30:00-04:00"]),
    ("T2 skip: the 2027-03-14 run is dropped",
     "30 2 * * *", "America/New_York", datetime(2027, 3, 13, 12), {"gap": "skip"},
     ["2027-03-15T02:30:00-04:00", "2027-03-16T02:30:00-04:00"]),
    ("T2/T4: every 15 minutes in the 02:00 hour collapses to one run at 03:00, then 03:00 itself is not doubled",
     "*/15 2,3 * * *", "America/New_York", datetime(2027, 3, 14, 6, 0), {},
     ["2027-03-14T03:00:00-04:00", "2027-03-14T03:15:00-04:00", "2027-03-14T03:30:00-04:00"]),
    ("T2: London's gap is 01:00-01:59 GMT (clocks go to 02:00 BST at 01:00 UTC)",
     "30 1 * * *", "Europe/London", datetime(2027, 3, 27, 12), {},
     ["2027-03-28T02:00:00+01:00", "2027-03-29T01:30:00+01:00"]),
    ("T3 first: 01:30 happens twice in New York on 2027-11-07, runs once on the first pass (EDT)",
     "30 1 * * *", "America/New_York", datetime(2027, 11, 6, 12), {},
     ["2027-11-07T01:30:00-04:00", "2027-11-08T01:30:00-05:00"]),
    ("T3 all: runs on both passes, an hour apart",
     "30 1 * * *", "America/New_York", datetime(2027, 11, 6, 12), {"overlap": "all"},
     ["2027-11-07T01:30:00-04:00", "2027-11-07T01:30:00-05:00", "2027-11-08T01:30:00-05:00"]),
    ("T3 all: interleaving, both passes of the hour in real-time order",
     "0,40 1 * * *", "America/New_York", datetime(2027, 11, 7, 4, 0), {"overlap": "all"},
     ["2027-11-07T01:00:00-04:00", "2027-11-07T01:40:00-04:00",
      "2027-11-07T01:00:00-05:00", "2027-11-07T01:40:00-05:00"]),
    ("T5: Lord Howe moves 30 minutes, 02:00 -> 02:30 on 2027-10-03",
     "15 2 * * *", "Australia/Lord_Howe", datetime(2027, 10, 1), {},
     ["2027-10-02T02:15:00+10:30", "2027-10-03T02:30:00+11:00", "2027-10-04T02:15:00+11:00"]),
    ("T5: Lord Howe 01:45 happens twice on 2027-04-04 (01:30-02:00 repeats)",
     "45 1 * * *", "Australia/Lord_Howe", datetime(2027, 4, 2), {"overlap": "all"},
     ["2027-04-03T01:45:00+11:00", "2027-04-04T01:45:00+11:00", "2027-04-04T01:45:00+10:30",
      "2027-04-05T01:45:00+10:30"]),
    ("T5: Santiago has no midnight on 2027-09-05, so a midnight job runs at 01:00",
     "0 0 * * *", "America/Santiago", datetime(2027, 9, 3, 12), {},
     ["2027-09-04T00:00:00-04:00", "2027-09-05T01:00:00-03:00", "2027-09-06T00:00:00-03:00"]),
    ("T5: Apia skipped 30 December 2011; the shifted run and the real 31 Dec midnight are one run (T4)",
     "0 0 * * *", "Pacific/Apia", datetime(2011, 12, 28, 12), {},
     ["2011-12-29T00:00:00-10:00", "2011-12-31T00:00:00+14:00", "2012-01-01T00:00:00+14:00"]),
    ("T5: Apia skip policy, the 30 December run is simply gone",
     "0 12 * * *", "Pacific/Apia", datetime(2011, 12, 28, 23), {"gap": "skip"},
     ["2011-12-29T12:00:00-10:00", "2011-12-31T12:00:00+14:00"]),
    ("T5: Dublin's 'negative DST' (winter time is the DST offset in tzdata) behaves like any other zone",
     "30 1 * * *", "Europe/Dublin", datetime(2027, 3, 27, 12), {},
     ["2027-03-28T02:00:00+01:00", "2027-03-29T01:30:00+01:00"]),
    ("T1: fixed-offset zone, no transitions",
     "0 9 * * MON-FRI", "UTC", datetime(2027, 3, 12, 12), {},
     ["2027-03-15T09:00:00+00:00", "2027-03-16T09:00:00+00:00"]),
]


@pytest.mark.parametrize("why,expr,zone,start,policy,want", CASES, ids=[c[0][:60] for c in CASES])
def test_dst_cases(why, expr, zone, start, policy, want):
    c = Cron(expr, tz=zone, **policy)
    got = c.take(start.replace(tzinfo=UTC), len(want))
    assert iso(got) == want, why
    check_against_oracle(c, start.replace(tzinfo=UTC), len(want))


@pytest.mark.parametrize("why,expr,zone,start,policy,want", CASES, ids=[c[0][:60] for c in CASES])
def test_dst_cases_backwards(why, expr, zone, start, policy, want):
    """prev() walks the same fire times in reverse (N1)."""
    c = Cron(expr, tz=zone, **policy)
    after_last = datetime.fromisoformat(want[-1]) + timedelta(seconds=1)
    got = c.take(after_last, len(want), reverse=True)
    assert iso(reversed(got)) == want, why


def test_n3_fold_is_set_on_second_pass():
    c = Cron("30 1 * * *", tz="America/New_York", overlap="all")
    a, b = c.take(datetime(2027, 11, 7, 0, tzinfo=UTC), 2)
    assert (a.fold, b.fold) == (0, 1)
    assert b.astimezone(UTC) - a.astimezone(UTC) == timedelta(hours=1)
    assert b - a == timedelta(0)  # the Python pitfall the README warns about: same-zone math uses wall time


def test_t4_strictly_increasing_through_a_whole_year_of_transitions():
    for zone in ["America/New_York", "Europe/London", "Australia/Lord_Howe", "America/Santiago"]:
        for policy in [{}, {"gap": "skip"}, {"overlap": "all"}]:
            c = Cron("*/30 0-3 * * *", tz=zone, **policy)
            got = [t.astimezone(UTC) for t in c.take(datetime(2027, 1, 1, tzinfo=UTC), 365 * 8)]
            assert all(a < b for a, b in zip(got, got[1:])), (zone, policy)


def test_after_inside_second_pass_still_finds_later_second_pass_runs():
    """N1 with overlap="all": `after` sits in the repeated hour, after the first pass of 01:40 but before its second."""
    c = Cron("40 1 * * *", tz="America/New_York", overlap="all")
    after = datetime(2027, 11, 7, 6, 10, tzinfo=UTC)  # 01:10 EST, second pass
    assert c.next(after).isoformat() == "2027-11-07T01:40:00-05:00"
    after_first_pass = datetime(2027, 11, 7, 5, 50, tzinfo=UTC)  # 01:50 EDT, first pass, after 01:40 EDT
    assert c.next(after_first_pass).isoformat() == "2027-11-07T01:40:00-05:00"
