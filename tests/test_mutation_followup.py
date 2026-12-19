"""Tests added after the final mutation run (docs/mutation.md), each for a surviving mutant that a test can catch.

They live in their own file so that re-running mutmut only re-tests what they cover."""

import io
import os
import struct
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from cronproof import Cron, CronError, parse
from cronproof import certify as cert
from cronproof import cli
from cronproof._days import first_weekday

UTC = timezone.utc


def test_v4_gap_ends_to_the_second_from_any_minute_of_the_gap():
    """Liberia, 7 January 1972: 00:00-00:44:29 never happened. Runs at 00:02 and 00:15 both move to 00:44:30 and run
    once (T4); the checker must find 00:44:30 from either minute, not a second later."""
    start = datetime(1972, 1, 1, tzinfo=UTC)
    runs = Cron("2,15 0 7 1 *", tz="Africa/Monrovia").take(start, 3)
    assert [t.isoformat() for t in runs] == ["1972-01-07T00:44:30+00:00", "1973-01-07T00:02:00+00:00",
                                             "1973-01-07T00:15:00+00:00"]
    assert cert.certify("2,15 0 7 1 *", "Africa/Monrovia", "shift", "first", start, runs, "next", 3).runs == 3
    for minute in range(45):
        assert cert._gap_end(datetime(1972, 1, 7, 0, minute), cert.ZoneInfo("Africa/Monrovia")) == datetime(
            1972, 1, 7, 0, 44, 30, tzinfo=UTC), minute


def test_c4_closed_pipe_stops_quietly_in_process(tmp_path, monkeypatch):
    """`cronproof next ... | head -1`: once the reader is gone, stdout is pointed at the null device and the exit code
    is 0. (tests/test_cli.py checks the same with a real pipe, but only in a child process.)"""
    target = tmp_path / "stdout"
    fd = os.open(target, os.O_WRONLY | os.O_CREAT)

    class ClosedPipe(io.TextIOBase):
        def write(self, text):
            raise BrokenPipeError(32, "Broken pipe")

        def fileno(self):
            return fd

    monkeypatch.setattr(sys, "stdout", ClosedPipe())
    try:
        assert cli.main(["next", "* * * * *", "-n", "3", "--from", "2027-01-01T00:00Z"]) == 0
        os.write(fd, b"written after the pipe closed")  # fd is the null device now
    finally:
        os.close(fd)
    assert target.read_bytes() == b""


def test_c4_ctrl_c_exits_130(monkeypatch):
    def interrupted(argv):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "run", interrupted)
    assert cli.main(["next", "* * * * *"]) == 130


def test_c4_main_reads_sys_argv_by_default(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["cronproof", "next", "0 0 * * *", "-n", "1", "--from", "2027-01-01T00:00Z"])
    assert cli.main() == 0 and capsys.readouterr().out == "2027-01-02T00:00:00+00:00\n"



def test_v3_first_day_of_the_calendar_keeps_its_later_minutes():
    """Chatham was UTC+12:13:48 then: 12:00 on 1 January of year 1 is still year 0 in UTC, so it is no run, but 12:30
    is. Leaving out the impossible minute must not leave out the rest of that hour."""
    start = datetime(1, 1, 1, 13, 0, tzinfo=cert.ZoneInfo("Pacific/Chatham"))
    runs = Cron("0,30 12 * * *", tz="Pacific/Chatham").take(start, 2, reverse=True)
    assert [t.isoformat() for t in runs] == ["0001-01-01T12:30:00+12:13:48"]
    assert cert.certify("0,30 12 * * *", "Pacific/Chatham", "shift", "first", start, runs, "prev", 2).runs == 1


def _footer_only_zone(rule: str):
    """A TZif file with no transitions, only a POSIX rule: zoneinfo applies the rule to every year, even year 1. No
    real IANA zone has DST in year 1, so this is the only way to test a DST change at the start of the calendar."""
    counts = (0, 0, 0, 0, 1, 4)  # UT/local flags, std/wall flags, leap seconds, transitions, types, name bytes
    block = b"TZif2" + bytes(15) + struct.pack(">6l", *counts) + struct.pack(">lbB", 3600, 0, 0) + b"XST\0"
    return ZoneInfo.from_file(io.BytesIO(block + block + f"\n{rule}\n".encode()))  # v1 block, v2 block, rule


def test_r4_prev_drains_held_runs_at_the_start_of_the_calendar():
    """Clocks go back from 03:00 to 02:00 on day 300 (27 October) of year 1, the first day this schedule matches.
    Each 02:xx is read twice; with --overlap first the earlier reading fires, and the search holds it until it knows
    nothing later is left. The calendar ends before that is known, so the held runs must still come out, in order."""
    zone = _footer_only_zone("XST-1XDT,J60/2,J300/3")
    assert datetime(1, 10, 27, 2, 30, tzinfo=zone).utcoffset().total_seconds() == 7200
    assert datetime(1, 10, 27, 2, 30, fold=1, tzinfo=zone).utcoffset().total_seconds() == 3600
    start = datetime(1, 10, 28, tzinfo=UTC)
    first = Cron("0,30 2 27 10 *", tz=zone).take(start, 5, reverse=True)
    assert [t.astimezone(UTC).isoformat() for t in first] == ["0001-10-27T00:30:00+00:00", "0001-10-27T00:00:00+00:00"]
    both = Cron("0,30 2 27 10 *", tz=zone, overlap="all").take(start, 5, reverse=True)
    assert [t.astimezone(UTC).strftime("%H:%M") for t in both] == ["01:30", "01:00", "00:30", "00:00"]


def test_r3_next_drains_held_runs_at_the_end_of_the_calendar():
    """The same zone in year 9999, the last year: with --overlap all the second reading of 02:30 is held until the
    search knows no earlier run is still to come. The calendar ends first, so it must still come out."""
    zone = _footer_only_zone("XST-1XDT,J60/2,J300/3")
    start = datetime(9999, 10, 26, tzinfo=UTC)
    both = Cron("30 2 27 10 *", tz=zone, overlap="all").take(start, 5)
    assert [t.astimezone(UTC).isoformat() for t in both] == ["9999-10-27T00:30:00+00:00", "9999-10-27T01:30:00+00:00"]
    assert [t.isoformat() for t in both] == ["9999-10-27T02:30:00+02:00", "9999-10-27T02:30:00+01:00"]


def test_r3_r4_last_and_first_wall_minutes_of_the_calendar_in_an_overlap():
    """Clocks go back at the very edges of the calendar: 23:00-23:59 on 31 December 9999 is read twice, and so is
    00:00-00:59 on 1 January of year 1 (offsets chosen so that every reading is inside years 1-9999). A run held at
    the last (first) wall minute must still come out when the search stops there."""
    end = _footer_only_zone("XST-1XDT,J60/2,J365/24")
    runs = Cron("59 23 31 12 *", tz=end, overlap="all").take(datetime(9999, 12, 30, tzinfo=UTC), 5)
    assert [t.isoformat() for t in runs] == ["9999-12-31T23:59:00+02:00", "9999-12-31T23:59:00+01:00"]
    start = _footer_only_zone("XST3XDT,J60/2,J1/1")
    runs = Cron("0 0 1 1 *", tz=start).take(datetime(1, 1, 2, tzinfo=UTC), 5, reverse=True)
    assert [t.isoformat() for t in runs] == ["0001-01-01T00:00:00-02:00"]
    runs = Cron("0 0 1 1 *", tz=start, overlap="all").take(datetime(1, 1, 2, tzinfo=UTC), 5, reverse=True)
    assert [t.isoformat() for t in runs] == ["0001-01-01T00:00:00-03:00", "0001-01-01T00:00:00-02:00"]


# ---- parser: the column of an error is where the first offending character is (P3, P11) ----

@pytest.mark.parametrize("expr, message, column", [
    ("0 0 1#2#3 * *", "'#' is only allowed in day-of-week", 5),
    ("0 0 * * 1/5L", "step must be a number, not '5L'", 10),
    ("0 0 * * 1-5L", "bad day-of-week value '5L'", 10),
    ("0 */2/3/4 * * *", "only one '/' is allowed in an item", 5),
    ("0 1-2-3-4 * * *", "only one '-' is allowed in a range", 5),
    ("0 1,2,x * * *", "hour does not accept names: 'x'", 6),
    ("0 1@2@3 * * *", "'@' is only allowed at the start of a macro", 3),
    ("\x0b* * * * *", "character 'U+000B' is not allowed", 0),  # only space, tab, CR and LF are trimmed
    ("* * * * *\x85", "character 'U+0085' is not allowed", 9),
    ("0 /5 * * *", "missing value in hour", 2),
    ("   ", "expression is empty", None),
])
def test_p11_first_offending_column(expr, message, column):
    with pytest.raises(CronError) as e:
        parse(expr)
    assert (e.value.message, e.value.column, e.value.expression) == (message, column, expr)


def test_p1_type_error_names_the_type():
    with pytest.raises(TypeError) as e:
        parse(5)
    assert str(e.value) == "cron expression must be a str, not int"


def test_cron_keeps_the_text_it_was_given():
    assert Cron(" @daily ").expression == " @daily "


def test_d6_first_weekday_is_cron_numbering():
    assert [first_weekday(2027, m) for m in (8, 2, 3, 1)] == [0, 1, 1, 5]  # 1 August 2027 is a Sunday
