"""explain() wording and check() findings (C5). The sentences are part of the interface, so they are pinned."""

from datetime import datetime, timezone

import pytest

from cronproof import Cron
from cronproof._check import check
from cronproof._explain import explain

UTC = timezone.utc
START = datetime(2027, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize("expr,text", [
    ("* * * * *", "Every minute"),
    ("*/15 9-17 * * MON-FRI", "Every 15 minutes, from 09:00 through 17:45 on Monday through Friday"),
    ("0 9 * * 1-5", "At 09:00 on Monday through Friday"),
    ("0 * * * *", "Every hour, on the hour"),
    ("5 * * * *", "At 5 minutes past every hour"),
    ("0 */2 * * *", "Every 2 hours, on the hour"),
    ("* 9 * * *", "Every minute from 09:00 through 09:59"),
    ("0 0 L * *", "At 00:00 on the last day of the month"),
    ("0 12 * * 5L", "At 12:00 on the last Friday of the month"),
    ("0 0 29 2 *", "At 00:00 on February 29"),
    ("15 10 * JAN-MAR,DEC SAT,SUN", "At 10:15 on Sunday and Saturday in January through March and December"),
    # the day rules are spelled out, because that is where people get surprised
    ("0 0 1,15 * MON", "At 00:00 on days 1 and 15 of the month, and also on every Monday"),
    ("0 0 */2 * MON", "At 00:00 on every 2nd day of the month (1, 3, 5, ..., 31), but only when that day is Monday"),
    ("0 0 * * MON-SUN", "At 00:00"),
])
def test_explain(expr, text):
    assert explain(Cron(expr).fields) == text


def codes(expr, tz=None, **kw):
    return [f.code for f in check(Cron(expr, tz=tz, **kw), START)]


def test_check_never_is_an_error_and_stops_there():
    found = check(Cron("0 0 31 11 *"), START)
    assert [(f.level, f.code) for f in found] == [("error", "never")]


def test_check_rare_lists_next_runs():
    (f,) = check(Cron("0 0 29 2 *"), START)
    assert f.code == "rare"
    assert f.message.endswith("2028-02-29, 2032-02-29, 2036-02-29")


def test_check_or_rule():
    assert codes("0 0 13 * FRI") == ["or-rule"]


def test_check_star_step_and_rule():
    assert codes("0 0 */2 * MON") == ["star-step"]
    assert codes("0 0 15 * */2") == ["star-step"]
    assert codes("0 0 * * MON") == []  # plain '*' is what people expect: no warning


def test_check_dst_gap_and_overlap_with_policies():
    msgs = [f.message for f in check(Cron("30 1 * * *", tz="Europe/London"), START)]
    assert msgs[0] == ("2027-03-28: 01:00-01:59 does not exist in Europe/London (clocks go forward); "
                       "the 01:30 run happens at 02:00 instead")
    assert msgs[1] == ("2027-10-31: 01:00-01:59 happens twice in Europe/London (clocks go back); "
                       "the 01:30 run happens once, on the first pass")
    skip_all = [f.message for f in check(Cron("*/20 1 * * *", tz="Europe/London", gap="skip", overlap="all"), START)]
    assert skip_all[0].endswith("the runs at 01:00, 01:20, 01:40 are skipped")
    assert skip_all[1].endswith("the runs at 01:00, 01:20, 01:40 each happen twice")


def test_check_lord_howe_half_hour():
    msgs = [f.message for f in check(Cron("45 1 * * *", tz="Australia/Lord_Howe", overlap="all"), START)]
    assert msgs[0] == ("2027-04-04: 01:30-01:59 happens twice in Australia/Lord_Howe (clocks go back); "
                       "the 01:45 run happens twice")  # 30 minutes apart, so no "an hour apart"


def test_check_no_dst_notes_for_jobs_outside_the_changed_hour():
    assert codes("0 9 * * *", tz="America/New_York") == []


def test_check_weekday_job_in_the_changed_hour_is_fine_because_clocks_change_on_sunday():
    assert codes("30 1 * * 1-5", tz="Europe/London") == []
    assert codes("30 1 * * 0", tz="Europe/London") == ["dst-gap", "dst-overlap", "dst-gap", "dst-overlap"]


def test_check_two_years_of_notes_is_capped():
    assert len(codes("* * * * *", tz="Europe/London")) == 4  # two springs, two autumns
