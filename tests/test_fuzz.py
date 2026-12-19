"""Hostile-input fuzzing with time limits (SPEC P1-P3, C4). Random bytes, any Unicode text, near-miss edits of valid
expressions and pathological shapes: every input either parses or raises CronError with a column, never another
exception, and never slowly. The limits are 20-100 times the times measured on a laptop, so they hold on slow CI
machines too; tools/hostile_table.py prints the measured times (docs/hostile.md)."""

import os
import time
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from cronproof import Cron, CronError
from cronproof import certify as cert
from cronproof._check import check
from cronproof._explain import explain
from cronproof.cli import main
from limits import limit
from strategies import ALL_ZONES, expressions

UTC = timezone.utc
SCALE = 10 if os.environ.get("CRONPROOF_DEEP") else 1
FUZZ = settings(max_examples=500 * SCALE, deadline=None, suppress_health_check=list(HealthCheck))
PARSE_LIMIT = limit(0.1)   # seconds, for any input up to the 1024-character limit and beyond
SEARCH_LIMIT = limit(1.0)  # seconds, for next/prev on any valid schedule, any zone, any start


def parse(text):
    """Cron(text) or the CronError it raises; anything else fails the test. Also returns the time taken."""
    t = time.perf_counter()
    try:
        result = Cron(text)
    except CronError as e:
        result = e
        assert e.column is None or 0 <= e.column <= len(text), (text, e.column)  # 0-based; len = "at the end"
        assert str(e) and "\n" not in str(e)
    took = time.perf_counter() - t
    assert took < PARSE_LIMIT, (text[:80], took)
    return result


def _roundtrip(text):
    result = parse(text)
    if isinstance(result, Cron):
        canonical = str(result)
        assert canonical.isascii() and canonical == canonical.strip()
        assert Cron(canonical) == result, (text, canonical)


@FUZZ
@given(st.binary(max_size=2048))
def test_random_bytes(data):
    for text in (data.decode("latin-1"), data.decode("utf-8", errors="replace"),
                 data.decode("utf-8", errors="surrogateescape")):
        _roundtrip(text)


@FUZZ
@given(st.text(max_size=300))
def test_any_unicode_text(text):
    _roundtrip(text)


CRON_ALPHABET = st.sampled_from(list("0123456789*/-,?#LW ") + ["MON", "JAN", "SUN", "@daily", "\t", " ",
                                                                    "​", "１", "١", "\x00", "\n"])


@FUZZ
@given(st.lists(CRON_ALPHABET, max_size=60).map("".join))
def test_cron_shaped_noise(text):
    _roundtrip(text)


@FUZZ
@given(expressions(), st.data())
def test_one_edit_away_from_a_valid_expression(expr, data):
    """Delete, insert or replace one character: the near misses a person types."""
    i = data.draw(st.integers(0, len(expr)))
    c = data.draw(st.sampled_from(list("0123456789*/-,?#L \t") + [" ", "x", "０", "-1"]))
    kind = data.draw(st.sampled_from(["delete", "insert", "replace"]))
    edited = {"delete": expr[:i] + expr[i + 1:], "insert": expr[:i] + c + expr[i:],
              "replace": expr[:i] + c + expr[i + 1:]}[kind]
    _roundtrip(edited)


PATHOLOGICAL = {
    "1 MB of commas": "1," * 500_000 + "1 * * * *",
    "1 MB of spaces": " " * 1_000_000,
    "1 MB without spaces": "*" * 1_000_000,
    "10,000 fields": " ".join(["*"] * 10_000),
    "511 list items": ",".join(["1"] * 511) + " * * * *",
    "steps of steps": "*/" * 400 + "1 * * * *",
    "300-digit number": "1" * 300 + " * * * *",
    "300-digit step": "*/" + "9" * 300 + " * * * *",
    "300-digit week number": "0 0 * * 1#" + "9" * 300,
    "nested ranges": "-".join(["1"] * 400) + " * * * *",
    "every special at once": "0-59/7,L,? 0-23/5 L,1-31/2 */3 5L,1#2,MON-FRI/2",
    "tabs and CRLF": "0\t0\t*\t*\t*\r\n",
    "only separators": ",,,, //// ---- #### ????",
    "zero-width joiner in a number": "1‍0 * * * *",
    "fullwidth digits": "０ ０ * * *",
    "Arabic-Indic digits": "٠ ٠ * * *",
    "right-to-left override": "‮0 0 * * *",
    "lone surrogate": "0 0 * * \udc80",
    "NUL in a field": "0 0\x00 * * *",
    "Turkish dotless i in a name": "0 0 * * FRİ",
    "German sharp s upper-cases to SS": "0 0 * ß * *",
    "ligature that upper-cases to two letters": "0 0 * * ﬀ",
}


@pytest.mark.parametrize("name", PATHOLOGICAL)
def test_pathological_shapes(name):
    _roundtrip(PATHOLOGICAL[name])


@settings(max_examples=150 * SCALE, deadline=None, suppress_health_check=list(HealthCheck))
@given(expressions(), st.sampled_from(ALL_ZONES), st.integers(1, 9998), st.integers(0, 365 * 24 * 60),
       st.sampled_from(["shift", "skip"]), st.sampled_from(["first", "all"]))
def test_search_time_limit_on_any_schedule_zone_and_year(expr, zone, year, minute, gap, overlap):
    c = Cron(expr, tz=zone, gap=gap, overlap=overlap)
    start = datetime(year, 1, 1, tzinfo=UTC) + timedelta(minutes=minute)
    t = time.perf_counter()
    c.take(start, 3)
    c.take(start, 3, reverse=True)
    took = time.perf_counter() - t
    assert took < SEARCH_LIMIT, (expr, zone, start, took)


@settings(max_examples=100 * SCALE, deadline=None, suppress_health_check=list(HealthCheck))
@given(expressions(), st.sampled_from(ALL_ZONES), st.integers(1975, 2090))
def test_explain_and_check_never_crash(expr, zone, year):
    c = Cron(expr, tz=zone)
    text = explain(c.fields)
    assert text and "\n" not in text
    t = time.perf_counter()
    for f in check(c, datetime(year, 1, 1, tzinfo=UTC)):
        assert f.level in ("info", "warning", "error") and f.message
    assert time.perf_counter() - t < limit(5.0)  # check probes 2 years of zone offsets hour by hour


@FUZZ
@given(st.text(max_size=200))
def test_checker_reader_refuses_cleanly(text):
    """The independent checker's own reader: a Rule or Refused, nothing else."""
    try:
        cert.read(text)
    except cert.Refused:
        pass


@settings(max_examples=200 * SCALE, deadline=None, suppress_health_check=list(HealthCheck))
@given(st.lists(st.one_of(st.text(max_size=40), st.sampled_from(
    ["next", "prev", "explain", "check", "--tz", "--from", "-n", "--gap", "--overlap", "--json", "--certify",
     "0 0 * * *", "Europe/London", "2027-03-28T01:30", "0", "1001", "-1", "now"])), max_size=8))
def test_cli_any_argv_exits_0_1_or_2_without_traceback(argv):
    """C4 for any argument list: argparse errors, bad times, bad zones all come back as exit 2 with one message."""
    import contextlib
    import io

    err = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as e:  # --help and --version exit through argparse
            code = e.code
    assert code in (0, 1, 2), (argv, code, err.getvalue()[-300:])
    assert "Traceback" not in err.getvalue()
