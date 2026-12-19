"""SPEC V1-V5: the independent checker. It must certify every right answer (the engine's and the oracle's) and refuse
every wrong one: a run left out, a run added, a run moved by a minute, two runs swapped, a repeat, the other pass of
an overlap, an answer that is too short or too long."""

import ast
import contextlib
import io
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from cronproof import Cron
from cronproof import certify as cert
from cronproof.cli import main
from oracle import fires_between
from procenv import child_env
from strategies import expressions, policies, start_instants, zones

UTC = timezone.utc
SRC = Path(cert.__file__)
SCALE = 10 if os.environ.get("CRONPROOF_DEEP") else 1
SETTINGS = settings(max_examples=150 * SCALE, deadline=None, suppress_health_check=[HealthCheck.too_slow])
NY = ZoneInfo("America/New_York")


def check(expr, tz, start, runs, gap="shift", overlap="first", direction="next", n=None):
    return cert.certify(expr, tz, gap, overlap, start, runs, direction, n)


def refused(*args, **kw):
    with pytest.raises(cert.Refused) as e:
        check(*args, **kw)
    return str(e.value)


# --- V4: no shared code ------------------------------------------------------------------------------------------

def test_v4_checker_imports_nothing_from_cronproof():
    """The checker reads the standard library only, so an engine bug cannot reach it through shared code."""
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"relative import in certify.py: from {'.' * node.level}{node.module}"
            imported.add(node.module.split(".")[0])
    assert imported <= {"__future__", "json", "re", "sys", "dataclasses", "datetime", "pathlib", "zoneinfo"}, imported


# --- V1-V3: right answers are certified --------------------------------------------------------------------------

@st.composite
def cases(draw):
    zone = draw(zones)
    return draw(expressions(dense=draw(st.booleans()))), zone, draw(start_instants(zone)), draw(policies), \
        draw(st.integers(1, 8)), draw(st.sampled_from(["next", "prev"]))


@SETTINGS
@given(cases())
def test_v1_engine_answers_are_certified(case):
    expr, zone, start, policy, n, direction = case
    c = Cron(expr, tz=zone, **policy)
    runs = c.take(start, n, reverse=direction == "prev")
    got = check(expr, zone, start, runs, policy["gap"], policy["overlap"], direction, n)
    assert got.runs == len(runs)


@SETTINGS
@given(cases())
def test_v1_oracle_answers_are_certified(case):
    """Three separate implementations agree: the oracle's minute walk, the checker's day walk, and (above) the engine."""
    expr, zone, start, policy, _, _ = case
    c = Cron(expr, tz=zone, **policy)
    runs = fires_between(c.fields, c.tz, start, start + timedelta(hours=40), **policy)
    assume(runs)
    check(expr, zone, start, runs, policy["gap"], policy["overlap"])


# --- V1-V3: wrong answers are refused ----------------------------------------------------------------------------

@st.composite
def answers(draw):
    """An engine answer with at least 2 runs, and the parameters it was asked with."""
    zone = draw(zones)
    expr = draw(expressions(dense=True))
    start = draw(start_instants(zone))
    policy = draw(policies)
    direction = draw(st.sampled_from(["next", "prev"]))
    n = draw(st.integers(2, 6))
    runs = Cron(expr, tz=zone, **policy).take(start, n, reverse=direction == "prev")
    return expr, zone, start, policy, direction, n, runs


def _refuse(expr, zone, start, policy, direction, n, runs):
    with pytest.raises(cert.Refused):
        check(expr, zone, start, runs, policy["gap"], policy["overlap"], direction, n)


@SETTINGS
@given(answers(), st.data())
def test_v1_a_run_left_out_is_refused(a, data):
    expr, zone, start, policy, direction, n, runs = a
    assume(len(runs) == n)
    i = data.draw(st.integers(0, n - 2))  # not the last one: that is V3 (too short), tested below
    _refuse(expr, zone, start, policy, direction, None, runs[:i] + runs[i + 1:])


@SETTINGS
@given(answers(), st.data())
def test_v1_a_run_moved_by_a_minute_or_an_hour_is_refused(a, data):
    expr, zone, start, policy, direction, n, runs = a
    assume(len(runs) == n)
    i = data.draw(st.integers(0, n - 1))
    delta = data.draw(st.sampled_from([timedelta(minutes=1), timedelta(minutes=-1), timedelta(hours=1),
                                       timedelta(hours=-1), timedelta(seconds=1)]))
    moved = runs[i].astimezone(UTC) + delta
    assume(all(moved != r.astimezone(UTC) for r in runs))
    forged = sorted([r.astimezone(UTC) for j, r in enumerate(runs) if j != i] + [moved],
                    reverse=direction == "prev")
    _refuse(expr, zone, start, policy, direction, n, forged)


@SETTINGS
@given(answers(), st.data())
def test_v2_swapped_or_repeated_runs_are_refused(a, data):
    expr, zone, start, policy, direction, n, runs = a
    assume(len(runs) == n)
    i = data.draw(st.integers(0, n - 2))
    swapped = runs[:i] + [runs[i + 1], runs[i]] + runs[i + 2:]
    _refuse(expr, zone, start, policy, direction, n, swapped)
    repeated = runs[:i + 1] + [runs[i]] + runs[i + 1:-1]
    _refuse(expr, zone, start, policy, direction, n, repeated)


@SETTINGS
@given(answers())
def test_v3_too_short_or_too_long_is_refused(a):
    expr, zone, start, policy, direction, n, runs = a
    assume(len(runs) == n)
    _refuse(expr, zone, start, policy, direction, n, runs[:-1])
    _refuse(expr, zone, start, policy, direction, n - 1, runs)
    _refuse(expr, zone, start, policy, direction, n, [])


def test_v1_other_pass_of_an_overlap_is_refused():
    start = datetime(2027, 11, 7, 4, tzinfo=UTC)  # 00:00 EDT
    first = datetime(2027, 11, 7, 1, 30, tzinfo=NY)
    second = first.replace(fold=1)
    assert check("30 1 * * *", NY, start, [first]).runs == 1
    assert "missing run 2027-11-07T01:30:00-04:00" in refused("30 1 * * *", NY, start, [second])  # first pass only
    assert "missing run" in refused("30 1 * * *", NY, start, [second], overlap="all")
    assert check("30 1 * * *", NY, start, [first, second], overlap="all").runs == 2


def test_v1_gap_runs_follow_the_policy():
    start = datetime(2027, 3, 14, 5, tzinfo=UTC)  # 00:00 EST, the night 02:00-02:59 does not exist
    shifted = datetime(2027, 3, 14, 7, tzinfo=UTC)  # 03:00 EDT
    next_day = datetime(2027, 3, 15, 6, 30, tzinfo=UTC)  # 02:30 EDT
    assert check("30 2 * * *", NY, start, [shifted, next_day], n=2).runs == 2
    assert "missing run" in refused("30 2 * * *", NY, start, [next_day], n=1)
    assert check("30 2 * * *", NY, start, [next_day], gap="skip", n=1).runs == 1
    old_offset_reading = datetime(2027, 3, 14, 7, 30, tzinfo=UTC)  # 03:30 EDT: what some libraries print
    assert "missing run 2027-03-14T03:00:00-04:00" in refused("30 2 * * *", NY, start, [old_offset_reading, next_day])
    assert "not a run" in refused("30 2 * * *", NY, start, [shifted, old_offset_reading, next_day])


def test_v1_apia_skipped_day():
    apia = ZoneInfo("Pacific/Apia")
    start = datetime(2011, 12, 29, tzinfo=apia)
    runs = [datetime(2011, 12, 31, tzinfo=apia), datetime(2012, 1, 1, tzinfo=apia)]
    assert check("0 0 * * *", apia, start, runs, n=2).runs == 2  # the shifted 30 Dec run is the 31 Dec run (T4)
    assert check("0 0 * * *", apia, start, runs, gap="skip", n=2).runs == 2
    # 0 12 30 12 *: shift runs it once at the end of the skipped day; skip never runs it that year
    assert check("0 12 30 12 *", apia, start, [runs[0]], n=1).runs == 1
    assert "not a run" in refused("0 12 30 12 *", apia, start, [runs[0]], gap="skip", n=1)


def test_v3_schedules_that_never_run():
    start = datetime(2027, 1, 1, tzinfo=UTC)
    assert check("0 0 30 2 *", "UTC", start, [], n=5) == cert.Certificate(0, 0, "")
    assert check("0 0 31 4,6,9,11 *", "UTC", start, [], n=1).runs == 0
    also = "only 0 of 1 runs given, but the schedule also runs at {}, after the start"
    assert refused("0 0 29 2 *", "UTC", start, [], n=1) == also.format("2028-02-29T00:00:00+00:00")  # leap days
    assert refused("0 0 30 2 MON", "UTC", start, [], n=1) == also.format("2027-02-01T00:00:00+00:00")  # OR rule
    fake = [datetime(2027, 2, 28, tzinfo=UTC)]
    assert refused("0 0 30 2 *", "UTC", start, fake, n=2) == \
        "run 1 (2027-02-28T00:00:00+00:00) is not a run of this schedule"


def test_v2_runs_must_be_after_the_start_and_carry_offsets():
    start = datetime(2027, 1, 1, 12, tzinfo=UTC)
    assert "not after" in refused("0 * * * *", "UTC", start, [start])
    assert "not before" in refused("0 * * * *", "UTC", start, [start], direction="prev")
    assert "offset" in refused("0 * * * *", "UTC", start, [datetime(2027, 1, 1, 13)])
    assert "offset" in refused("0 * * * *", "UTC", datetime(2027, 1, 1), [])


@pytest.mark.parametrize("bad", ["", "* * * *", "61 * * * *", "* * * * MONDAY", "*/0 * * * *", "5-1 * * * *",
                                 "* * * * 1#6", "* * * * 1#x", "x * * * *"])
def test_v5_unreadable_expressions_are_refused(bad):
    assert refused(bad, "UTC", datetime(2027, 1, 1, tzinfo=UTC), [])


def test_v5_bad_policy_or_zone_is_refused():
    start = datetime(2027, 1, 1, tzinfo=UTC)
    assert "gap must be" in refused("* * * * *", "UTC", start, [], gap="later")
    assert "unknown time zone" in refused("* * * * *", "Mars/Olympus", start, [])
    assert "unknown time zone" in refused("* * * * *", "../etc/passwd", start, [])


def test_v1_macros_and_names_read_the_same_as_the_engine():
    start = datetime(2027, 3, 1, tzinfo=UTC)
    for expr in ["@daily", "@HOURLY", "@weekly", "@monthly", "@yearly", "0 9 * JAN-MAR MON-FRI", "0 0 L * *",
                 "0 0 * * 5L", "0 0 * * 1#2", "0 0 * * MON-SUN", "0 0 ? * 7", "0 0 1,15 * MON"]:
        runs = Cron(expr).take(start, 5)
        assert check(expr, "UTC", start, runs, n=5).runs == 5, expr


# --- V5: the command-line forms ----------------------------------------------------------------------------------

def test_v5_cli_certify_prints_the_answer_and_exit_0(capsys):
    assert main(["next", "30 2 * * *", "--tz", "America/New_York", "--from", "2027-03-13T00:00", "-n", "3",
                 "--certify", "--json"]) == 0
    out, err = capsys.readouterr()
    answer = json.loads(out)
    assert answer["runs"][1] == "2027-03-14T03:00:00-04:00"
    assert err.startswith("certified: 3 runs")
    assert cert.from_json(answer).runs == 3


def test_v5_cli_certify_never(capsys):
    assert main(["next", "0 0 30 2 *", "--from", "2027-01-01T00:00Z", "--certify"]) == 0
    assert capsys.readouterr().err == "certified: no runs, and the independent checker finds none in years 1-9999\n"


def test_v5_cli_exit_3_when_the_engine_is_wrong(monkeypatch, capsys):
    """Plant a bug in the engine (drop the 2nd run): the checker refuses and the CLI exits 3."""
    real = Cron.take
    monkeypatch.setattr(Cron, "take", lambda self, start, n, reverse=False: (lambda r: r[:1] + r[2:])(
        real(self, start, n + 1, reverse)))
    assert main(["next", "0 * * * *", "--from", "2027-01-01T00:00Z", "-n", "3", "--certify"]) == 3
    assert "REFUSED" in capsys.readouterr().err


class Ran:
    def __init__(self, returncode, stdout, stderr):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def run_module(args, stdin=None):
    """`python -m cronproof.certify ARGS`, called in this process (cert.main) with its own stdin and streams."""
    out, err = io.StringIO(), io.StringIO()
    real_stdin = sys.stdin
    sys.stdin = io.TextIOWrapper(io.BytesIO((stdin or "").encode("utf-8")), encoding="utf-8")
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cert.main(list(args))
    finally:
        sys.stdin = real_stdin
    return Ran(code, out.getvalue(), err.getvalue())


def run_module_process(args, stdin=None):
    return subprocess.run([sys.executable, "-m", "cronproof.certify", *args], input=stdin, capture_output=True,
                          text=True, timeout=60, env=child_env())


def test_v5_module_exit_codes(tmp_path):
    good = {"expression": "0 0 * * *", "tz": "Europe/London", "from": "2027-03-27T12:00:00+00:00", "n": 2,
            "runs": ["2027-03-28T00:00:00+00:00", "2027-03-29T00:00:00+01:00"]}
    path = tmp_path / "a.json"
    path.write_text(json.dumps(good), encoding="utf-8")
    r = run_module([str(path)])
    assert (r.returncode, r.stdout.split(":")[0]) == (0, "CERTIFIED"), r
    bad = dict(good, runs=["2027-03-28T00:00:00+00:00", "2027-03-29T00:00:00+00:00"])  # 01:00 BST, not midnight
    r = run_module(["-"], json.dumps(bad))
    assert r.returncode == 1 and "REFUSED" in r.stdout and "missing run 2027-03-29T00:00:00+01:00" in r.stdout
    assert run_module(["-"], "{not json").returncode == 2
    assert run_module([]).returncode == 2
    assert run_module([str(tmp_path / "missing.json")]).returncode == 2
    r = run_module(["-"], json.dumps({"runs": []}))
    assert r.returncode == 1 and "bad answer file" in r.stdout


def test_v5_real_process_matches_main(tmp_path):
    """real process: `python -m cronproof.certify` gives the same exit code and output as cert.main()."""
    path = tmp_path / "a.json"
    path.write_text(json.dumps({"expression": "0 0 * * *", "from": "2027-01-01T00:00:00+00:00", "n": 1,
                                "runs": ["2027-01-02T00:00:00+00:00"]}), encoding="utf-8")
    for args in ([str(path)], [], [str(tmp_path / "missing.json")]):
        a, b = run_module(args), run_module_process(args)
        assert (a.returncode, a.stdout) == (b.returncode, b.stdout), args
    assert run_module([str(path)]).returncode == 0


# --- Exact refusals, the calendar's ends, the checker's own reader (tests added from the mutation run) -----------

J1 = datetime(2027, 1, 1, tzinfo=UTC)


def at(*a):
    return datetime(*a, tzinfo=UTC)


def test_v3_a_short_answer_is_refused_with_the_run_it_left_out():
    days = [at(2027, 1, 2), at(2027, 1, 3)]
    assert refused("0 0 * * *", "UTC", J1, days, n=3) == (
        "only 2 of 3 runs given, but the schedule also runs at 2027-01-04T00:00:00+00:00, after the last run given")
    back = [at(2027, 1, 9), at(2027, 1, 8)]
    assert refused("0 0 * * *", "UTC", at(2027, 1, 10), back, direction="prev", n=3) == (
        "only 2 of 3 runs given, but the schedule also runs at 0001-01-01T00:00:00+00:00, before the last run given")
    assert refused("0 0 * * *", "UTC", at(2027, 1, 10), [], direction="prev", n=1) == (
        "only 0 of 1 runs given, but the schedule also runs at 0001-01-01T00:00:00+00:00, before the start")
    assert check("0 0 * * *", "UTC", J1, [], n=0) == cert.Certificate(0, 0, "")  # nothing asked, nothing owed


@pytest.mark.parametrize("tz", [timezone(timedelta(hours=14)), timezone(timedelta(hours=-11)), "America/New_York",
                                "Asia/Manila", "Pacific/Kiritimati", "UTC"])
@pytest.mark.parametrize("expr", ["0 * * * *", "0 0 * * *", "59 23 31 12 *", "0 0 1 1 *"])
@pytest.mark.parametrize("start, direction", [(at(1, 1, 1), "next"), (at(1, 1, 2, 12), "prev"), (at(1, 1, 1), "prev"),
                                              (at(9999, 12, 30), "next"), (at(9999, 12, 31, 23, 59), "next"),
                                              (at(9999, 12, 31, 23, 59), "prev")])
def test_v3_the_ends_of_the_calendar(tz, expr, start, direction):
    """Near years 1 and 9999 the engine returns fewer than n runs (N4): certified, because no other run exists in
    years 1-9999; and wall times whose instant a datetime cannot hold (00:00 on 1 Jan 0001 at UTC+14) never run."""
    c = Cron(expr, tz=tz)
    runs = c.take(start, 3, reverse=direction == "prev")
    assert check(expr, c.tz, start, runs, direction=direction, n=3).runs == len(runs)


def test_v1_certificate_names_the_days_it_read():
    got = check("0 0 * * *", "UTC", J1, [at(2027, 1, 2), at(2027, 1, 3)], n=2)
    assert got == cert.Certificate(2, 4, "2026-12-31 to 2027-01-03")  # the day before the start, through the last


def test_v5_the_first_missing_run_is_named():
    span = "the schedule runs then, and it lies inside the answer's span"
    assert refused("0 * * * *", "UTC", J1, [at(2027, 1, 1, 1), at(2027, 1, 1, 4)]) == \
        f"missing run 2027-01-01T02:00:00+00:00: {span}"
    assert refused("0 * * * *", "UTC", at(2027, 1, 1, 5), [at(2027, 1, 1, 4), at(2027, 1, 1, 1)], direction="prev") \
        == f"missing run 2027-01-01T03:00:00+00:00: {span}"


def test_v5_order_and_count_refusals_name_the_run():
    hours = [at(2027, 1, 1, h) for h in (1, 2, 3)]
    assert refused("0 * * * *", "UTC", J1, [hours[0], hours[2], hours[1]]) == \
        "run 3 (2027-01-01T02:00:00+00:00) is out of order or repeated"
    assert refused("0 * * * *", "UTC", J1, [hours[0], hours[0]]) == \
        "run 2 (2027-01-01T01:00:00+00:00) is out of order or repeated"
    assert refused("0 * * * *", "UTC", hours[1], [hours[0]]) == \
        "run 1 (2027-01-01T01:00:00+00:00) is not after the start"
    assert refused("0 * * * *", "UTC", hours[1], [hours[2]], direction="prev") == \
        "run 1 (2027-01-01T03:00:00+00:00) is not before the start"
    assert refused("0 * * * *", "UTC", J1, hours, n=2) == "3 runs given, 2 asked for"
    assert refused("0 * * * *", "UTC", J1, [hours[0], at(2027, 1, 1, 1, 30)]) == \
        "run 2 (2027-01-01T01:30:00+00:00) is not a run of this schedule"
    assert refused("0 * * * *", "UTC", J1, [datetime(2027, 1, 1, 1)]) == "every time must carry an offset"
    assert refused("0 * * * *", "UTC", J1, [], direction="sideways") == \
        "gap must be shift|skip, overlap first|all, direction next|prev"
    assert refused("0 * * * *", "UTC", J1, [], overlap="both") == \
        "gap must be shift|skip, overlap first|all, direction next|prev"


def test_v1_defaults_and_zone_spellings():
    assert cert.certify("0 * * * *", "UTC", "shift", "first", J1, [at(2027, 1, 1, 1)]).runs == 1  # direction: next
    for name in ("utc", "Utc", "UTC"):
        assert check("0 * * * *", name, J1, [at(2027, 1, 1, 1)], n=1).runs == 1


@pytest.mark.parametrize("bad, why", [
    ("0 0 * FOO *", "cannot read 'FOO'"), ("0 0 1 XYZ *", "cannot read 'XYZ'"), ("0 0 * * JAN", "cannot read 'JAN'"),
    ("60 * * * *", "'60' is out of range"), ("* * * *", "cannot read '* * * *': it needs 5 fields"),
    ("0 0 * * 1#6", "cannot read '1#6'"), ("0 0 * * 1#2#3", "cannot read '1#2#3'"), ("0 0 * * L", "cannot read 'L'"),
    ("1-2-3 * * * *", "cannot read '2-3'"), ("5-1 * * * *", "cannot read '5-1': reversed range"),
    ("*/0 * * * *", "cannot read '*/0'"), ("*/x * * * *", "cannot read '*/x'"),
])
def test_v5_reader_refusals_say_what_they_could_not_read(bad, why):
    assert refused(bad, "UTC", J1, []) == why


@pytest.mark.parametrize("expr", [
    "0 0 L,15 * *", "0 0 15,L * *", "0 0 * * 5L,1", "0 0 * * 1,5L", "0 0 * * 1#2,3", "0 0 * * 3,1#2", "0 0 * * FRIL",
    "0 0 * * 7L", "0 0 * * 05L", "0 0 * * TUE-SUN/3", "0 0 * * MON-SUN", "0 0 * * SUN-SUN", "0 0 * * */3",
    "0 0 ? * 7", "0 0 L 2 *", "0 0 29 2 *", "0 0 * 2 2#5", "0 0 1 2 *", "0 0 */10 * 1-3",
])
@pytest.mark.parametrize("year", [1999, 2096])  # 2000 is a leap year; 2100 is not
def test_v4_reader_and_day_rules_agree_with_the_engine(expr, year):
    """Every special item the reader handles, mixed with plain ones in both orders, over leap and non-leap years."""
    start = at(year, 1, 1)
    for direction in ("next", "prev"):
        runs = Cron(expr).take(start, 12, reverse=direction == "prev")
        assert len(runs) == 12
        assert check(expr, "UTC", start, runs, direction=direction, n=12).runs == 12
        assert refused(expr, "UTC", start, runs[:-1], direction=direction, n=12).startswith("only 11 of 12")


def test_v4_leap_february_in_the_checker():
    """2096 is a leap year, 2100 is not: a forged 29 February 2100 is refused, and the real last days certify."""
    start = at(2099, 12, 31)
    real = [at(2100, 2, 28), at(2101, 2, 28)]
    assert check("0 0 L 2 *", "UTC", start, real, n=2).runs == 2
    assert refused("0 0 L 2 *", "UTC", start, [at(2100, 2, 27, 0)]) == \
        "run 1 (2100-02-27T00:00:00+00:00) is not a run of this schedule"
    assert refused("0 0 28 2 *", "UTC", at(2096, 2, 27), [at(2096, 2, 28), at(2096, 2, 29)]) == \
        "run 2 (2096-02-29T00:00:00+00:00) is not a run of this schedule"


def test_v4_day_matches_checks_the_month_itself():
    rule = cert.read("0 0 * 1 *")
    assert cert.day_matches(rule, datetime(2027, 1, 31).date())
    assert not cert.day_matches(rule, datetime(2027, 2, 1).date())


def test_v5_from_json_defaults_and_n():
    base = {"expression": "0 * * * *", "from": "2027-01-01T00:00:00+00:00", "runs": ["2027-01-01T01:00:00+00:00"]}
    assert cert.from_json(base) == cert.Certificate(1, 2, "2026-12-31 to 2027-01-01")  # UTC, shift, first, next
    assert cert.from_json(dict(base, n=1)).runs == 1
    with pytest.raises(cert.Refused, match="^only 1 of 2 runs given"):
        cert.from_json(dict(base, n=2))
    with pytest.raises(cert.Refused, match="^bad answer file: 'from'$"):
        cert.from_json({"runs": []})
    with pytest.raises(cert.Refused, match="^bad answer file: "):
        cert.from_json(dict(base, n="two"))
    ny = dict(base, tz="America/New_York", runs=["2026-12-31T20:00:00-05:00"])
    assert cert.from_json(ny).runs == 1
    skip = {"expression": "30 2 * * *", "tz": "America/New_York", "from": "2027-03-14T05:00:00+00:00",
            "runs": ["2027-03-15T02:30:00-04:00"], "n": 1}
    with pytest.raises(cert.Refused, match="^missing run 2027-03-14T03:00:00-04:00"):
        cert.from_json(skip)  # gap defaults to shift
    assert cert.from_json(dict(skip, gap="skip")).runs == 1
    both = {"expression": "30 1 * * *", "tz": "America/New_York", "from": "2027-11-07T04:00:00+00:00",
            "runs": ["2027-11-07T01:30:00-04:00", "2027-11-07T01:30:00-05:00"]}
    with pytest.raises(cert.Refused, match="is not a run of this schedule"):
        cert.from_json(both)  # overlap defaults to first
    assert cert.from_json(dict(both, overlap="all")).runs == 2
    back = dict(base, runs=["2026-12-31T23:00:00+00:00"])
    with pytest.raises(cert.Refused, match="is not after the start"):
        cert.from_json(back)  # direction defaults to next
    assert cert.from_json(dict(back, direction="prev")).runs == 1


# ---- gaps that end on a second, short answers seen from far-off zones, and the module's exact output ----

def test_v2_a_gap_that_ends_on_a_second():
    """Liberia moved from UTC-0:44:30 to UTC at midnight on 7 January 1972, so 00:00-00:44:29 never happened."""
    start = datetime(1972, 1, 1, tzinfo=UTC)
    shift = Cron("15 0 7 1 *", tz="Africa/Monrovia").take(start, 2)
    assert [t.isoformat() for t in shift] == ["1972-01-07T00:44:30+00:00", "1973-01-07T00:15:00+00:00"]
    assert cert.certify("15 0 7 1 *", "Africa/Monrovia", "shift", "first", start, shift, "next", 2).runs == 2
    late = [shift[0] + timedelta(seconds=1), shift[1]]  # one second late is a different answer
    with pytest.raises(cert.Refused, match="missing run 1972-01-07T00:44:30"):
        cert.certify("15 0 7 1 *", "Africa/Monrovia", "shift", "first", start, late, "next", 2)
    skip = Cron("15 0 7 1 *", tz="Africa/Monrovia", gap="skip").take(start, 1)
    assert cert.certify("15 0 7 1 *", "Africa/Monrovia", "skip", "first", start, skip, "next", 1).runs == 1


def refusal(*args):
    with pytest.raises(cert.Refused) as e:
        cert.certify(*args)
    return str(e.value)


def test_v3_short_answers_name_the_run_left_out_in_any_zone():
    # 23:00 on 30 December at UTC-12 is already 1 January in the far east: the run 30 minutes later is still found
    start = datetime(2026, 12, 30, 22, 59, tzinfo=ZoneInfo("Etc/GMT+12"))
    first = Cron("0,30 23 * * *", tz="Etc/GMT+12").next(start)
    assert refusal("0,30 23 * * *", "Etc/GMT+12", "shift", "first", start, [first], "next", 2) == (
        "only 1 of 2 runs given, but the schedule also runs at 2026-12-30T23:30:00-12:00, after the last run given")
    # backwards to the first day of the calendar at UTC+14: midnight on 1 January of year 1 is year 0 in UTC
    start = datetime(1, 1, 2, 0, 30, tzinfo=ZoneInfo("Etc/GMT-14"))
    assert refusal("0 0 * * *", "Etc/GMT-14", "shift", "first", start, [], "prev", 1) == (
        "only 0 of 1 runs given, but the schedule also runs at 0001-01-02T00:00:00+14:00, before the start")
    assert refusal("0 0 * * *", "UTC", "shift", "first", datetime(1, 1, 1, tzinfo=UTC), [], "next", 1) == (
        "only 0 of 1 runs given, but the schedule also runs at 0001-01-02T00:00:00+00:00, after the start")


@pytest.mark.parametrize("gap, overlap, start, expr, left_out", [
    ("shift", "first", "2027-03-14T00:00", "30 2 * * *", "2027-03-14T03:00:00-04:00"),   # moved out of the gap
    ("skip", "first", "2027-03-14T00:00", "30 2 * * *", "2027-03-15T02:30:00-04:00"),
    ("shift", "all", "2027-11-07T01:45-04:00", "30 1 * * *", "2027-11-07T01:30:00-05:00"),  # second pass
    ("shift", "first", "2027-11-07T01:45-04:00", "30 1 * * *", "2027-11-08T01:30:00-05:00"),
])
def test_v3_the_run_left_out_follows_the_dst_policy(gap, overlap, start, expr, left_out):
    s = datetime.fromisoformat(start)
    s = s if s.tzinfo else s.replace(tzinfo=ZoneInfo("America/New_York"))
    assert refusal(expr, "America/New_York", gap, overlap, s, [], "next", 1) == (
        f"only 0 of 1 runs given, but the schedule also runs at {left_out}, after the start")


def test_v5_module_output_exactly(tmp_path, monkeypatch):
    def answer(**kw):
        obj = dict({"expression": "0 0 * * *", "tz": "UTC", "from": "2027-01-01T00:00:00+00:00"}, **kw)
        return json.dumps(obj)
    one = run_module(["-"], answer(runs=["2027-01-02T00:00:00+00:00"], n=1))
    assert (one.returncode, one.stdout) == (0, "CERTIFIED: 1 run; every matching minute of 3 days "
                                               "(2026-12-31 to 2027-01-02) checked\n")
    two = run_module(["-"], answer(runs=["2027-01-02T00:00:00+00:00", "2027-01-03T00:00:00+00:00"], n=2))
    assert two.stdout.startswith("CERTIFIED: 2 runs; every matching minute of 4 days")
    none = run_module(["-"], answer(expression="0 0 30 2 *", runs=[], n=3))
    assert (none.returncode, none.stdout) == (0, "CERTIFIED: no runs, and the schedule has none in years 1-9999 "
                                                 "beyond the start\n")
    usage = run_module(["a.json", "b.json"])
    assert (usage.returncode, usage.stdout, usage.stderr) == (2, "", "usage: python -m cronproof.certify ANSWER.json"
                                                                     "   (- for stdin)\n")
    bad = run_module(["-"], "{not json")
    assert (bad.returncode, bad.stderr) == (2, "certify: cannot read the answer: Expecting property name enclosed in "
                                               "double quotes: line 1 column 2 (char 1)\n")
    gone = run_module([str(tmp_path / "missing.json")])
    assert gone.returncode == 2 and gone.stderr.startswith("certify: cannot read the answer: [Errno 2] ")
    # a file is read as UTF-8 whatever the locale, and the command line is read when no list is passed
    path = tmp_path / "a.json"
    path.write_bytes(answer(runs=["2027-01-02T00:00:00+00:00"], n=1, note="café ☕").encode("utf-8"))
    monkeypatch.setattr(sys, "argv", ["certify", str(path)])
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert cert.main() == 0
    assert out.getvalue().startswith("CERTIFIED: 1 run;")
