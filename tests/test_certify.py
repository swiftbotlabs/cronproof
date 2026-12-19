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
    assert imported <= {"__future__", "json", "re", "sys", "dataclasses", "datetime", "zoneinfo"}, imported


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
    assert check("0 0 30 2 *", "UTC", start, [], n=5).runs == 0
    assert check("0 0 31 4,6,9,11 *", "UTC", start, [], n=1).runs == 0
    assert "does run" in refused("0 0 29 2 *", "UTC", start, [], n=1)       # leap days exist
    assert "does run" in refused("0 0 30 2 MON", "UTC", start, [], n=1)     # OR rule: Mondays in February
    fake = [datetime(2027, 2, 28, tzinfo=UTC)]
    assert "never runs" in refused("0 0 30 2 *", "UTC", start, fake, n=2)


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
    assert "no day of any year" in capsys.readouterr().err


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
    sys.stdin = io.StringIO(stdin or "")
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
