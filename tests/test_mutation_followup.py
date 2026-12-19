"""Tests added after the final mutation run (docs/mutation.md), each for a surviving mutant that a test can catch.

They live in their own file so that re-running mutmut only re-tests what they cover."""

import io
import os
import sys
from datetime import datetime, timezone

from cronproof import Cron
from cronproof import certify as cert
from cronproof import cli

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
