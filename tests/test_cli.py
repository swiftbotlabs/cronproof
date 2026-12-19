"""Command-line rules C1-C5.

Most tests call cronproof.cli.main() in this process (fast, and an exception escaping main() fails the test, which is
what "no traceback" means). The tests marked `real process` run `python -m cronproof` in a subprocess, the way a judge
would, to cover the entry point, exit codes as the shell sees them and a closed pipe.
"""

import contextlib
import io
import json
import subprocess
import sys

import pytest

from cronproof.cli import main
from procenv import child_env


def cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(args))
        except SystemExit as e:  # only argparse's own --help and --version exit; a real process exits the same way
            code = e.code
    return code, out.getvalue(), err.getvalue()


def cli_process(*args, stdin=None):
    p = subprocess.run([sys.executable, "-m", "cronproof", *args], capture_output=True, text=True, timeout=60,
                       input=stdin, env=child_env())
    return p.returncode, p.stdout, p.stderr


def test_c1_next_text_output():
    code, out, err = cli("next", "30 2 * * *", "--tz", "America/New_York", "--from", "2027-03-13T00:00", "-n", "3")
    assert code == 0, err
    assert out.split() == ["2027-03-13T02:30:00-05:00", "2027-03-14T03:00:00-04:00", "2027-03-15T02:30:00-04:00"]


def test_c1_prev_json_output():
    code, out, _ = cli("prev", "0 0 1 * *", "--from", "2027-03-15T00:00Z", "-n", "2", "--json")
    assert code == 0
    assert json.loads(out) == ["2027-03-01T00:00:00+00:00", "2027-02-01T00:00:00+00:00"]


def test_c1_policies_reach_the_engine():
    code, out, _ = cli("next", "30 1 * * *", "--tz", "America/New_York", "--from", "2027-11-07T00:00-04:00",
                       "--overlap", "all", "-n", "2")
    assert out.split() == ["2027-11-07T01:30:00-04:00", "2027-11-07T01:30:00-05:00"]
    code, out, _ = cli("next", "30 2 * * *", "--tz", "America/New_York", "--from", "2027-03-14T00:00-05:00",
                       "--gap", "skip", "-n", "1")
    assert out.split() == ["2027-03-15T02:30:00-04:00"]


def test_c1_explain():
    code, out, _ = cli("explain", "0 9 * * MON-FRI")
    assert code == 0
    assert out.splitlines() == ["At 09:00 on Monday through Friday", "canonical: 0 9 * * 1-5"]


def test_c2_naive_from_is_read_in_tz():
    code, out, _ = cli("next", "0 * * * *", "--tz", "Asia/Kolkata", "--from", "2027-01-01T10:30", "-n", "1")
    assert out.strip() == "2027-01-01T11:00:00+05:30"


def test_c2_naive_from_in_a_gap_is_refused():
    code, out, err = cli("next", "* * * * *", "--tz", "America/New_York", "--from", "2027-03-14T02:30")
    assert code == 2 and out == ""
    assert "does not exist in America/New_York" in err


def test_c2_naive_from_in_an_overlap_names_both_readings():
    code, _, err = cli("next", "* * * * *", "--tz", "America/New_York", "--from", "2027-11-07T01:30")
    assert code == 2
    assert "-04:00 (first) or -05:00 (second)" in err


@pytest.mark.parametrize("bad", ["2027-13-01T00:00", "2027-02-30T00:00", "yesterday", "2027-01-01", "",
                                 "2027-01-01T00:00+25:00", "２０２７-01-01T00:00", "2027-01-01T24:00"])
def test_c2_bad_from(bad):
    code, _, err = cli("next", "* * * * *", "--from", bad)
    assert code == 2
    assert "Traceback" not in err


def test_c2_from_with_seconds_and_z():
    code, out, _ = cli("next", "* * * * *", "--from", "2027-01-01T10:00:30.5Z", "-n", "1")
    assert out.strip() == "2027-01-01T10:01:00+00:00"


@pytest.mark.parametrize("n", ["0", "1001", "-1", "abc", "1e3", "99999999999999999999"])
def test_c3_n_limits(n):
    code, _, err = cli("next", "* * * * *", "-n", n)
    assert code == 2 and "Traceback" not in err


def test_c3_n_upper_bound_works():
    code, out, _ = cli("next", "* * * * *", "--from", "2027-01-01T00:00Z", "-n", "1000")
    assert code == 0 and len(out.split()) == 1000


def test_c4_parse_error_has_caret_under_the_column():
    code, out, err = cli("next", "0 0 * * FUNDAY")
    assert code == 2 and out == ""
    lines = err.splitlines()
    assert lines[0].startswith("cronproof: error: unknown day-of-week name 'FUNDAY'")
    assert lines[1] == "  0 0 * * FUNDAY"
    assert lines[2] == "  " + " " * 8 + "^"


def test_c4_check_exit_codes():
    assert cli("check", "0 0 30 2 *")[0] == 1
    assert cli("check", "0 0 1,15 * MON")[0] == 0  # a warning is not a failure
    assert cli("check", "0 9 * * *")[0] == 0


@pytest.mark.parametrize("argv", [
    [], ["next"], ["next", ""], ["frobnicate"], ["next", "* * * * *", "--tz", ""], ["next", "* * * * *", "--tz",
                                                                                     "Mars/Olympus_Mons"],
    ["next", "* * * * *", "--gap", "maybe"], ["next", "\x7f"], ["explain", "@reboot"], ["next", "x" * 100000],
])
def test_c4_bad_input_never_prints_a_traceback(argv):
    code, _, err = cli(*argv)
    assert code == 2
    assert "Traceback" not in err and err.startswith(("cronproof: error:", "usage:"))


def test_c5_check_lists_dst_dates():
    code, out, _ = cli("check", "*/30 1 * * *", "--tz", "Europe/London", "--from", "2027-01-01T00:00Z", "--json")
    findings = json.loads(out)
    codes = [(f["code"], f["message"][:10]) for f in findings]
    assert ("dst-gap", "2027-03-28") in codes
    assert ("dst-overlap", "2027-10-31") in codes
    assert all(f["level"] == "warning" for f in findings)


def test_c5_check_text_for_clean_schedule():
    code, out, _ = cli("check", "0 9 * * *", "--tz", "Asia/Tokyo")
    assert (code, out.strip()) == (0, "ok: no surprises found")


def test_never_firing_next_says_so():
    code, out, err = cli("next", "0 0 31 4 *")
    assert code == 0 and out == ""
    assert "can never run" in err


def test_end_of_time_is_quiet():
    code, out, err = cli("next", "* * * * *", "--from", "9999-12-31T23:59Z")
    assert code == 0 and out == "" and "no run times" in err


@pytest.mark.skipif(sys.platform == "win32", reason="needs a POSIX shell and head(1)")
def test_broken_pipe_is_quiet():
    p = subprocess.run(f'"{sys.executable}" -m cronproof next "* * * * *" -n 1000 | head -1', shell=True,
                       capture_output=True, text=True, timeout=60, env=child_env())
    assert len(p.stdout.splitlines()) == 1
    assert "Traceback" not in p.stderr and "BrokenPipe" not in p.stderr


@pytest.mark.parametrize("argv", [
    ["next", "30 2 * * *", "--tz", "America/New_York", "--from", "2027-03-13T00:00", "-n", "3"],
    ["explain", "@hourly"], ["check", "0 0 30 2 *"], ["next", "0 0 * * FUNDAY"], ["next", "* * * * *", "-n", "0"], [],
])
def test_real_process_gives_the_same_answer_as_main(argv, monkeypatch):
    """real process: the entry point, the exit code and both streams match the in-process call exactly."""
    monkeypatch.setenv("COLUMNS", "100")  # argparse wraps usage text to the terminal width
    monkeypatch.setenv("NO_COLOR", "1")   # Python 3.14 argparse colours help on terminals
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    assert cli_process(*argv) == cli(*argv)
