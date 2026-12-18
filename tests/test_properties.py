"""Property tests. The engine is compared with the brute-force oracle on random schedules, zones and start times
(mostly within 36 hours of a real DST change), and the N5 properties are checked on random input."""

import os
from datetime import timedelta, timezone

from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from cronproof import Cron, CronError
from oracle import day_matches, fires_between
from strategies import ALL_ZONES, DST_ZONES, expressions, policies, start_instants, zones

UTC = timezone.utc
WINDOW = timedelta(hours=60)
SCALE = 10 if os.environ.get("CRONPROOF_DEEP") else 1  # see conftest.py


def examples(n):
    return n * SCALE


SETTINGS = settings(max_examples=examples(300), deadline=None, suppress_health_check=[HealthCheck.too_slow])


def utc(ts):
    return [t.astimezone(UTC) for t in ts]


@st.composite
def cases(draw, dense=True):
    zone = draw(zones)
    return draw(expressions(dense=dense)), zone, draw(start_instants(zone)), draw(policies)


@SETTINGS
@given(cases())
def test_next_matches_oracle_near_dst_changes(case):
    """T1-T4, N1: every fire in a 60-hour window, in order, exactly as the minute-by-minute oracle finds them."""
    expr, zone, start, policy = case
    c = Cron(expr, tz=zone, **policy)
    want = fires_between(c.fields, c.tz, start, start + WINDOW, **policy)
    got = []
    for t in c.iter(start):
        if t.astimezone(UTC) >= start + WINDOW:
            break
        got.append(t)
    assert utc(got) == want


@SETTINGS
@given(cases())
def test_prev_matches_oracle_near_dst_changes(case):
    """N1 backwards: the same fires, found from the end of the window walking back."""
    expr, zone, start, policy = case
    c = Cron(expr, tz=zone, **policy)
    end = start + WINDOW
    want = fires_between(c.fields, c.tz, start, end, **policy)
    got = []
    for t in c.iter(end, reverse=True):
        if t.astimezone(UTC) <= start:
            break
        got.append(t)
    assert utc(reversed(got)) == want


@settings(max_examples=examples(300), deadline=None)
@given(cases(dense=False))
def test_n5_properties_on_any_schedule(case):
    expr, zone, start, policy = case
    c = Cron(expr, tz=zone, **policy)
    n = c.next(start)
    p = c.prev(start)
    if n is not None:
        assert n.astimezone(UTC) > start
        back = c.prev(n)
        assert back is None or back.astimezone(UTC) <= start
    if p is not None:
        assert p.astimezone(UTC) < start
        fwd = c.next(p)
        assert fwd is not None and fwd.astimezone(UTC) >= start
    if n is not None and p is not None:
        assert c.can_fire


@settings(max_examples=examples(150), deadline=None)
@given(cases(dense=False))
def test_sparse_schedule_next_has_nothing_before_it(case):
    """No fire is skipped: the oracle finds nothing strictly between `start` and next(start) (checked up to 3 days)."""
    expr, zone, start, policy = case
    c = Cron(expr, tz=zone, **policy)
    n = c.next(start)
    horizon = start + timedelta(days=3)
    end = min(n.astimezone(UTC), horizon) if n is not None else horizon
    assert fires_between(c.fields, c.tz, start, end, **policy) == []
    if n is not None and n.astimezone(UTC) < horizon:
        assert fires_between(c.fields, c.tz, start, n.astimezone(UTC) + timedelta(minutes=1), **policy) == [
            n.astimezone(UTC)]


@settings(max_examples=examples(1000), deadline=None)
@given(expressions(), st.integers(1, 9999))
def test_day_rules_match_oracle_for_every_month_of_a_year(expr, year):
    """D1-D6: the engine's matching days equal the oracle's, for all 12 months of a random year in 1..9999."""
    import calendar
    from cronproof._days import month_days
    c = Cron(expr)
    for month in range(1, 13):
        if month not in c.fields.months:
            continue
        want = [d for d in range(1, calendar.monthrange(year, month)[1] + 1) if day_matches(c.fields, year, month, d)]
        assert list(month_days(c.fields, year, month)) == want, (year, month)


@settings(max_examples=examples(500), deadline=None)
@given(expressions())
def test_p10_canonical_round_trip(expr):
    c = Cron(expr)
    again = Cron(str(c))
    assert again.fields == c.fields
    assert str(again) == str(c)


@settings(max_examples=examples(2000), deadline=None)
@given(st.text(max_size=60))
def test_p1_any_text_parses_or_raises_cron_error(text):
    try:
        Cron(text)
    except CronError as e:
        assert e.column is None or 0 <= e.column < len(text)


ALPHABET = st.sampled_from(list("0123456789*,-/?#@LW \t") + ["MON", "jan", "SUN", "L", "99", "٣", "\n"])


@settings(max_examples=examples(2000), deadline=None)
@given(st.lists(ALPHABET, max_size=25).map("".join))
def test_p1_cron_shaped_noise_parses_or_raises_cron_error(text):
    try:
        c = Cron(text)
    except CronError:
        return
    assert Cron(str(c)).fields == c.fields  # anything accepted has a canonical form that means the same


@settings(max_examples=examples(60), deadline=None)
@given(st.sampled_from(ALL_ZONES), st.integers(1975, 2090))
def test_any_zone_daily_job_runs_once_per_local_day(zone, year):
    """A daily job fires on every local date exactly once, gaps and overlaps included (T2/T3 defaults)."""
    from datetime import datetime
    c = Cron("30 1 * * *", tz=zone)
    start = datetime(year, 1, 1, tzinfo=UTC)
    got = c.take(start, 400)
    dates = [t.date() for t in got]
    assert len(dates) == len(set(dates))
    assume(len(dates) > 1)
    # consecutive runs are on consecutive local dates, except where a zone skipped a whole date (Pacific/Apia 2011)
    for a, b in zip(dates, dates[1:]):
        assert (b - a).days in (1, 2)


def test_zone_lists_are_real():
    assert len(ALL_ZONES) > 300
    for z in DST_ZONES:
        Cron("* * * * *", tz=z)
