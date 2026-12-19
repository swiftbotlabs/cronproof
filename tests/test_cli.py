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
from zoneinfo import ZoneInfo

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


# ---- C2 time parsing and every command-line message, pinned ----

from datetime import datetime, timedelta, timezone  # noqa: E402

from cronproof.cli import UsageError, _parse_time  # noqa: E402

UTC = timezone.utc


@pytest.mark.parametrize("text, want", [
    ("2027-01-01T10:00", datetime(2027, 1, 1, 10, 0, tzinfo=UTC)),                  # no seconds: exactly :00
    ("2027-01-01 10:00:05", datetime(2027, 1, 1, 10, 0, 5, tzinfo=UTC)),
    (" 2027-01-01T10:00 ", datetime(2027, 1, 1, 10, 0, tzinfo=UTC)),
    ("2027-01-01T10:00:30.5Z", datetime(2027, 1, 1, 10, 0, 30, 500000, tzinfo=UTC)),
    ("2027-01-01T10:00:30.000001Z", datetime(2027, 1, 1, 10, 0, 30, 1, tzinfo=UTC)),
    ("2027-01-01T10:00z", datetime(2027, 1, 1, 10, 0, tzinfo=UTC)),
    ("2027-01-01T10:00-05:30", datetime(2027, 1, 1, 15, 30, tzinfo=UTC)),
    ("2027-01-01T10:00+05:45", datetime(2027, 1, 1, 4, 15, tzinfo=UTC)),
    ("2027-01-01T10:00+23:59", datetime(2026, 12, 31, 10, 1, tzinfo=UTC)),
])
def test_c2_times_with_and_without_offsets(text, want):
    got = _parse_time(text, UTC)
    assert got == want and got.microsecond == want.microsecond and got.second == want.second


def test_c2_offsets_keep_their_sign_and_minutes():
    assert _parse_time("2027-01-01T10:00-05:30", UTC).utcoffset() == -timedelta(hours=5, minutes=30)
    assert _parse_time("2027-01-01T10:00+05:45", UTC).utcoffset() == timedelta(hours=5, minutes=45)
    assert _parse_time("2027-01-01T10:00", ZoneInfo("Asia/Kolkata")).utcoffset() == timedelta(hours=5, minutes=30)


@pytest.mark.parametrize("argv, err", [
    (["--from", "yesterday"], "--from must look like 2027-03-14T02:30, 2027-03-14T02:30:00+01:00 or now, not "
                              "'yesterday'"),
    (["--from", "2027-01-01T00:00+24:00"], "--from offset +24:00 is out of range"),
    (["--from", "2027-01-01T00:00+00:60"], "--from offset +00:60 is out of range"),
    (["--tz", "America/New_York", "--from", "2027-03-14T02:30"],
     "--from 2027-03-14T02:30 does not exist in America/New_York (the clocks skip it); add an offset to say which "
     "instant you mean"),
    (["--tz", "America/New_York", "--from", "2027-11-07T01:30"],
     "--from 2027-11-07T01:30 happens twice in America/New_York; add an offset: -04:00 (first) or -05:00 (second)"),
    (["--tz", "Asia/Tokyo", "--from", "0001-01-01T00:00"], "--from '0001-01-01T00:00' is outside the supported years"),
    (["--tz", "Mars/Olympus"], "unknown time zone 'Mars/Olympus'"),
])
def test_c2_c4_from_errors_are_one_exact_line(argv, err):
    assert cli("next", "* * * * *", *argv) == (2, "", f"cronproof: error: {err}\n")


def test_c2_impossible_dates_say_why():
    code, out, err = cli("next", "* * * * *", "--from", "2027-02-30T00:00")
    assert (code, out) == (2, "")
    assert err.startswith("cronproof: error: --from '2027-02-30T00:00' is not a real time: ")  # + Python's reason
    assert err.count("\n") == 1


@pytest.mark.parametrize("n, err", [("0", "argument -n: must be between 1 and 1000, not 0"),
                                    ("1001", "argument -n: must be between 1 and 1000, not 1001"),
                                    ("abc", "argument -n: must be a whole number 1-1000, not 'abc'"),
                                    ("12345678", "argument -n: must be a whole number 1-1000, not '12345678'")])
def test_c3_n_errors_then_usage(n, err):
    code, out, text = cli("next", "* * * * *", "-n", n)
    lines = text.splitlines()
    assert (code, out, lines[0]) == (2, "", f"cronproof: error: {err}")
    assert lines[1].startswith("usage: cronproof next [-h]") and text.endswith("expression\n")


def test_c4_missing_argument_then_usage():
    code, out, text = cli("next")
    assert text.startswith("cronproof: error: the following arguments are required: expression\nusage: cronproof next ")
    assert text.endswith("expression\n") and not text.endswith("\n\n") and (code, out) == (2, "")


def test_c1_certify_text_and_json(capsys):
    code, out, err = cli("next", "0 * * * *", "--from", "2027-01-01T00:00", "-n", "2", "--certify")
    assert (code, out) == (0, "2027-01-01T01:00:00+00:00\n2027-01-01T02:00:00+00:00\n")
    assert err == "certified: 2 runs; every matching minute of 2 days checked independently\n"
    code, out, err = cli("prev", "0 * * * *", "--tz", "Asia/Kolkata", "--from", "2027-01-01T00:00", "-n", "1",
                         "--gap", "skip", "--overlap", "all", "--certify", "--json")
    assert out == json.dumps({"expression": "0 * * * *", "tz": "Asia/Kolkata", "gap": "skip", "overlap": "all",
                              "direction": "prev", "from": "2027-01-01T00:00:00+05:30", "n": 1,
                              "runs": ["2026-12-31T23:00:00+05:30"]}, indent=2) + "\n"
    assert err == "certified: 1 run; every matching minute of 3 days checked independently\n"


def test_c1_plain_json_and_quiet_ends():
    assert cli("next", "0 0 * * *", "--from", "2027-01-01T00:00Z", "-n", "2", "--json") == \
        (0, '["2027-01-02T00:00:00+00:00", "2027-01-03T00:00:00+00:00"]\n', "")
    assert cli("next", "0 0 31 4 *") == (0, "", "no run times: this schedule can never run\n")
    assert cli("next", "* * * * *", "--from", "9999-12-31T23:59Z") == (0, "", "no run times\n")
    assert cli("explain", "0 0 30 2 *") == (0, "At 00:00 on day 30 of the month in February\ncanonical: 0 0 30 2 *\n"
                                               "note: no date ever matches, so this schedule never runs\n", "")


def test_c5_check_json_and_text():
    code, out, _ = cli("check", "0 0 13 * FRI", "--json")
    assert code == 0 and json.loads(out) == [{"level": "warning", "code": "or-rule", "message": (
        "both day fields are set, so cron runs on day 13 of the month OR on every Friday, not only on days that "
        "match both")}]
    code, out, _ = cli("check", "0 0 30 2 *")
    assert (code, out) == (1, "error: this schedule can never run: no date matches it in any year\n")
    code, out, _ = cli("check", "30 1 * * *", "--tz", "Europe/London", "--from", "2027-01-01T00:00Z",
                       "--gap", "skip", "--overlap", "all")
    assert out.splitlines()[:2] == [
        "warning: 2027-03-28: 01:00-01:59 does not exist in Europe/London (clocks go forward); the 01:30 run is skipped",
        "warning: 2027-10-31: 01:00-01:59 happens twice in Europe/London (clocks go back); the 01:30 run happens "
        "twice, an hour apart"]


def test_c4_help_and_version_exit_zero():
    code, out, _ = cli("--version")
    assert (code, out.strip()) == (0, "cronproof 0.1.0")
    code, out, _ = cli("next", "--help")
    assert code == 0
    flat = " ".join(out.split())
    for text in ['cron expression in quotes, e.g. "30 2 * * *"', "IANA time zone, e.g. Europe/London (default UTC)",
                 "start time (ISO 8601, default now)", "how many (1-1000, default 5)",
                 "print a JSON array (an answer object with --certify)",
                 "check the answer with the independent checker (SPEC V); exit 3 if it is refused"]:
        assert f" {text} " in f" {flat} ", text  # whole words: "XXtextXX" must not pass
    code, out, _ = cli("--help")
    flat = " ".join(out.split())
    for text in ["Cron schedules that stay right across DST changes.", "next run times", "previous run times",
                 "say in English what the schedule does", "warn about surprising behaviour, including DST"]:
        assert f" {text} " in f" {flat} ", text
    code, out, _ = cli("check", "--help")
    assert " look at DST changes from here (default now) " in " ".join(out.split()) + " "


def test_c3_five_runs_by_default():
    code, out, err = cli("next", "0 0 * * *", "--from", "2027-01-01T00:00Z")
    assert (code, err) == (0, "") and out.split() == [f"2027-01-0{d}T00:00:00+00:00" for d in range(2, 7)]
    code, out, _ = cli("prev", "0 0 * * *", "--from", "2027-01-01T00:00Z")
    assert out.split()[-1] == "2026-12-27T00:00:00+00:00" and len(out.split()) == 5


@pytest.mark.parametrize("command", ["next", "check"])
@pytest.mark.parametrize("option, good, bad", [("--gap", ("shift", "skip"), "later"),
                                              ("--overlap", ("first", "all"), "both")])
def test_c1_policy_choices(command, option, good, bad):
    for value in good:
        assert cli(command, "30 2 * * *", "--tz", "America/New_York", option, value,
                   "--from", "2027-03-14T00:00")[0] == 0
    code, out, err = cli(command, "* * * * *", option, bad)
    assert (code, out) == (2, "")
    assert err.startswith(f"cronproof: error: argument {option}: invalid choice: '{bad}' (choose from ")


def test_c5_check_json_is_indented_by_two():
    code, out, _ = cli("check", "0 0 13 * FRI", "--json")
    assert code == 0 and out == json.dumps(json.loads(out), indent=2) + "\n" and out.startswith('[\n  {\n    "level"')


def test_c2_seconds_count_in_a_gap_that_ends_on_a_second():
    monrovia = ZoneInfo("Africa/Monrovia")  # 1972-01-07: 00:00-00:44:29 never happened
    assert _parse_time("1972-01-07T00:44:45", monrovia) == datetime(1972, 1, 7, 0, 44, 45, tzinfo=UTC)
    assert _parse_time("1972-01-07T00:44:30", monrovia) == datetime(1972, 1, 7, 0, 44, 30, tzinfo=UTC)
    with pytest.raises(UsageError, match="does not exist in Africa/Monrovia"):
        _parse_time("1972-01-07T00:44:29.999999", monrovia)
