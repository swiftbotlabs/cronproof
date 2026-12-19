"""explain() wording and check() findings (C5). The sentences are part of the interface, so they are pinned."""

from datetime import datetime, timedelta, timezone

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


# ---- more wording, one case per branch (each sentence read and checked by hand) ----

@pytest.mark.parametrize("expr,text", [
    ("0,30 * * * *", "Every 30 minutes"),
    ("0 1-7 * * *", "Every hour, on the hour, from 01:00 through 07:00"),
    ("0,30 9,12,15 * * *", "At 09:00, 09:30, 12:00, 12:30, 15:00 and 15:30"),  # 6 times are listed
    ("0,20,40 9,12,17 * * *", "Every 20 minutes, during the hours 09:00, 12:00 and 17:00"),
    ("* 9,17 * * *", "Every minute of the hours 09:00 and 17:00"),
    ("0 9 * 6 *", "At 09:00 in June"),
    ("0 0 15 6 MON", "At 00:00 on day 15 of the month, and also on every Monday in June"),
    ("0 0 1,2,3 6 *", "At 00:00 on June 1, June 2 and June 3"),
    ("0 0 1,2,3,4 6 *", "At 00:00 on days 1 through 4 of the month in June"),
    ("0 0 31 1 *", "At 00:00 on January 31"),
    ("0 0 */15 6 *", "At 00:00 on every 15th day of the month (1, 16, 31) in June"),  # not "June 31"
    ("0 0 30 2 *", "At 00:00 on day 30 of the month in February"),
    ("0 0 */10 * *", "At 00:00 on every 10th day of the month (1, 11, 21, ..., 31)"),
    ("0 0 1,2 * *", "At 00:00 on days 1 and 2 of the month"),
    ("0 0 1,2,5,6 * *", "At 00:00 on days 1, 2, 5 and 6 of the month"),
    ("0 0 1,15,20 * *", "At 00:00 on days 1, 15 and 20 of the month"),
    ("0 0 L,15 * *", "At 00:00 on day 15 of the month and the last day of the month"),
    ("0 0 * * */2", "At 00:00 on Sunday, Tuesday, Thursday and Saturday"),
    ("0 0 */2 * *", "At 00:00 on every 2nd day of the month (1, 3, 5, ..., 31)"),
    ("0 0 */2 * 0-6", "At 00:00 on every 2nd day of the month (1, 3, 5, ..., 31)"),
    ("0 0 1-31 * */2", "At 00:00 on Sunday, Tuesday, Thursday and Saturday"),
    ("0 0 */2 * */2", "At 00:00 on every 2nd day of the month (1, 3, 5, ..., 31), but only when that day is "
                      "Sunday, Tuesday, Thursday or Saturday"),
    ("0 0 */2 * MON,FRI", "At 00:00 on every 2nd day of the month (1, 3, 5, ..., 31), but only when that day is "
                          "Monday or Friday"),
    ("0 0 13 * 5", "At 00:00 on day 13 of the month, and also on every Friday"),
    ("0 0 1-31 * MON", "At 00:00 on every day of the month, and also on every Monday"),
    ("0 0 1 * 0-6", "At 00:00 on day 1 of the month, and also on every day of the week"),
    ("0 0 1 * 5L", "At 00:00 on day 1 of the month, and also on the last Friday of the month"),
    ("0 0 L * 1-5", "At 00:00 on the last day of the month, and also on every Monday through Friday"),
    ("0 0 * * 5L,1#2,2#1", "At 00:00 on the first Tuesday of the month, the second Monday of the month and the last "
                           "Friday of the month"),
    ("0 0 * * 6#1,3#1,1#1", "At 00:00 on the first Monday of the month, the first Wednesday of the month and the first "
                            "Saturday of the month"),
    ("0 0 * * 1-5,7L", "At 00:00 on Monday through Friday and the last Sunday of the month"),
    ("0 0 ? * 1-7", "At 00:00"),
])
def test_explain_branches(expr, text):
    assert explain(Cron(expr).fields) == text


ORDINAL = {2: "2nd", 3: "3rd", 4: "4th", 10: "10th", 11: "11th", 12: "12th", 13: "13th", 14: "14th", 20: "20th",
           21: "21st", 22: "22nd", 23: "23rd", 24: "24th", 30: "30th"}


@pytest.mark.parametrize("step", range(2, 31))
def test_explain_every_day_of_month_step(step):
    days = list(range(1, 32, step))
    shown = ", ".join(map(str, days[:3])) + (f", ..., {days[-1]}" if len(days) > 3 else "")
    nth = ORDINAL.get(step, f"{step}th")
    assert explain(Cron(f"0 0 */{step} * *").fields) == f"At 00:00 on every {nth} day of the month ({shown})"


def messages(expr, tz=None, start=START, years=2, **kw):
    return [(f.level, f.code, f.message) for f in check(Cron(expr, tz=tz, **kw), start, years)]


LONDON_GAP = "2027-03-28: 01:00-01:59 does not exist in Europe/London (clocks go forward); "
LONDON_OVERLAP = "2027-10-31: 01:00-01:59 happens twice in Europe/London (clocks go back); "


def test_check_messages_for_the_day_rules():
    assert messages("0 0 31 11 *") == [("error", "never", "this schedule can never run: no date matches it in any year")]
    assert messages("0 0 29 2 *") == [("warning", "rare", "this schedule does not run every year; next runs: "
                                                          "2028-02-29, 2032-02-29, 2036-02-29")]
    assert messages("0 0 29 2 *", start=datetime(9997, 1, 1, tzinfo=UTC)) == [
        ("warning", "rare", "this schedule does not run every year; next runs: none before year 10000")]
    assert messages("0 0 13 * FRI") == [("warning", "or-rule", "both day fields are set, so cron runs on day 13 of "
                                         "the month OR on every Friday, not only on days that match both")]
    assert messages("0 0 1 * 5L")[0][2] == ("both day fields are set, so cron runs on day 1 of the month OR on the last "
                                            "Friday of the month, not only on days that match both")
    star = ("the {} field starts with '*', so cron treats it as unrestricted and uses the AND rule: the job runs only "
            "on days that match both day fields")
    assert messages("0 0 */2 * MON") == [("warning", "star-step", star.format("day-of-month"))]
    assert messages("0 0 15 * */2") == [("warning", "star-step", star.format("day-of-week"))]
    assert messages("0 0 L * */2") == [("warning", "star-step", star.format("day-of-week"))]


@pytest.mark.parametrize("expr, kw, gap, overlap", [
    ("*/15 1 * * *", {}, "the runs at 01:00, 01:15, 01:30, 01:45 happen once, at 02:00",
     "the runs at 01:00, 01:15, 01:30, 01:45 each happen once, on the first pass"),            # 4 runs: all named
    ("*/10 1 * * *", {}, "the runs at 01:00, 01:10, 01:20, 01:30 ... happen once, at 02:00",
     "the runs at 01:00, 01:10, 01:20, 01:30 ... each happen once, on the first pass"),        # 6 runs: 4 and "..."
    ("* 1 * * *", {}, "the runs at 01:00, 01:01, 01:02, 01:03 ... happen once, at 02:00",
     "the runs at 01:00, 01:01, 01:02, 01:03 ... each happen once, on the first pass"),
    ("0,30 1,2 * * *", {}, "the runs at 01:00, 01:30 happen once, at 02:00",                   # 02:00 is not in the gap
     "the runs at 01:00, 01:30 each happen once, on the first pass"),
    ("30 1 * * *", {"gap": "skip"}, "the 01:30 run is skipped", "the 01:30 run happens once, on the first pass"),
    ("30 1 * * *", {"overlap": "all"}, "the 01:30 run happens at 02:00 instead", "the 01:30 run happens twice, an hour apart"),
])
def test_check_dst_sentences(expr, kw, gap, overlap):
    found = messages(expr, "Europe/London", **kw)
    assert found[:2] == [("warning", "dst-gap", LONDON_GAP + gap), ("warning", "dst-overlap", LONDON_OVERLAP + overlap)]


def test_check_a_change_the_job_misses_does_not_hide_the_next_one():
    assert [m[2][:10] for m in messages("30 1 * 10 *", "Europe/London")] == ["2027-10-31", "2028-10-29"]


def test_check_new_york_overlap_all():
    assert messages("30 1 * * *", "America/New_York", overlap="all")[0][2].endswith(
        "the 01:30 run happens twice, an hour apart")


def test_check_dst_notes_stop_at_eight():
    found = messages("30 1 * * *", "Europe/London", years=5)  # 10 changes in 5 years
    assert len(found) == 8 and found[-1][2].startswith("2030-10-27")


def test_check_looks_exactly_732_days_ahead():
    change = datetime(2029, 3, 25, 1, tzinfo=UTC)  # London's spring change in 2029
    assert len(messages("30 1 * * *", "Europe/London", start=change - timedelta(days=732))) == 5
    assert len(messages("30 1 * * *", "Europe/London", start=change - timedelta(days=733))) == 4


def test_explain_or_joins_weekdays_and_last_weekdays():
    assert explain(Cron("0 0 */2 * MON,5L").fields) == ("At 00:00 on every 2nd day of the month (1, 3, 5, ..., 31), "
                                                       "but only when that day is Monday or the last Friday of the month")


def test_check_dates_are_local_dates():
    # Anchorage changes at 11:00 UTC: 14 March there, already 15 March in the far east
    assert messages("30 2 * * *", "America/Anchorage")[0][2] == (
        "2027-03-14: 02:00-02:59 does not exist in America/Anchorage (clocks go forward); "
        "the 02:30 run happens at 03:00 instead")


def test_check_five_runs_show_four_and_dots():
    assert messages("*/12 1 * * *", "Europe/London")[0][2] == LONDON_GAP + (
        "the runs at 01:00, 01:12, 01:24, 01:36 ... happen once, at 02:00")


@pytest.mark.parametrize("start", [datetime(2027, 1, 1, 0, 0, 0, 500000, tzinfo=UTC),
                                   datetime(2027, 1, 1, 0, 0, 59, 999999, tzinfo=UTC),
                                   datetime(2027, 3, 28, 0, 59, 59, 999999, tzinfo=UTC)])  # just before the change
def test_check_any_start_instant_gives_the_same_notes(start):
    assert messages("*/20 1 * * *", "Europe/London", start=start)[:2] == messages("*/20 1 * * *", "Europe/London")[:2]
