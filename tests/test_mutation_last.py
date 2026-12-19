"""Tests added after the mutation re-run (docs/mutation.md). A separate file, so that mutmut re-tests only what they
cover."""

from datetime import datetime, timezone

from cronproof import Cron

from test_mutation_followup import _footer_only_zone

UTC = timezone.utc


def test_n4_t3_only_run_left_is_held_to_the_end_of_the_calendar():
    """Start between the two readings of the last 02:30 of the calendar (a rule-only zone, clocks back at 03:00 on
    27 October): the first reading is already past, the second is the only run left, and nothing was given before."""
    zone = _footer_only_zone("XST-1XDT,J60/2,J300/3")
    runs = Cron("30 2 27 10 *", tz=zone, overlap="all").take(datetime(9999, 10, 27, 1, 0, tzinfo=UTC), 5)
    assert [t.isoformat() for t in runs] == ["9999-10-27T02:30:00+01:00"]
