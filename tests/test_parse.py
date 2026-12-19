"""Parsing rules P1-P10 from SPEC.md. Expected values are worked out by hand from the spec, not printed by the code."""

import pytest

from cronproof import Cron, CronError
from cronproof._parse import parse_fields


def fields(expr):
    return parse_fields(expr)


# ---- P1 input type ----

@pytest.mark.parametrize("bad", [None, 5, b"* * * * *", ["*"] * 5, 3.0])
def test_p1_non_str_is_type_error(bad):
    with pytest.raises(TypeError):
        Cron(bad)


def test_p1_cron_error_is_value_error_with_column():
    with pytest.raises(ValueError) as e:
        Cron("* * * * 8")
    assert isinstance(e.value, CronError)
    assert e.value.column == 8


# ---- P2 size ----

def test_p2_over_1024_rejected_before_anything_else():
    with pytest.raises(CronError, match="longer than 1024"):
        Cron("*" + " " * 1024 + "* * * *")


def test_p2_exactly_1024_is_parsed():
    expr = "0 0 * * *" + " " * (1024 - 9)
    assert len(expr) == 1024
    assert str(Cron(expr)) == "0 0 * * *"


# ---- P3 characters ----

@pytest.mark.parametrize("expr,col", [
    ("٣ * * * *", 0),        # Arabic-Indic digit three: int() would accept it
    ("３ * * * *", 0),        # fullwidth digit three
    ("1 2 3 4 ½", 8),        # vulgar fraction one half
    ("0\x00 * * * *", 1),         # NUL
    ("0 *\n* * *", None),         # newline inside the expression (column checked below)
    ("0 * * * *;rm", 9),
    ("0 * * * * ​", 10),     # zero-width space
    ("0 0 * * MOŃ", 11),    # combining accent
    ("+5 * * * *", 0),
    ("0.5 * * * *", 1),
])
def test_p3_disallowed_characters(expr, col):
    with pytest.raises(CronError, match="not allowed") as e:
        Cron(expr)
    if col is not None:
        assert e.value.column == col


def test_p3_values_are_ascii_digits_even_without_the_character_check():
    """Defence in depth: the value reader itself refuses non-ASCII digits (int() would accept them)."""
    from cronproof._parse import FIELDS, _value
    for digits in ["\u0663", "\uff13", "1\u0663", "\u00b2"]:
        with pytest.raises(CronError):
            _value(digits, 0, FIELDS[0], digits)


def test_p3_newline_inside_reports_its_column():
    with pytest.raises(CronError) as e:
        Cron("0 *\n* * *")
    assert e.value.column == 3


def test_p3_edge_whitespace_is_ignored_and_columns_still_point_at_the_original():
    assert str(Cron(" \t\r\n0 0 * * *\r\n")) == "0 0 * * *"
    with pytest.raises(CronError) as e:
        Cron("   99 * * * *")
    assert e.value.column == 3


# ---- P4 fields ----

@pytest.mark.parametrize("expr", ["", "   ", "\t\r\n"])
def test_p4_empty(expr):
    with pytest.raises(CronError, match="empty"):
        Cron(expr)


@pytest.mark.parametrize("expr,n", [("*", 1), ("* *", 2), ("* * * *", 4)])
def test_p4_too_few_fields(expr, n):
    with pytest.raises(CronError, match=f"got {n}"):
        Cron(expr)


@pytest.mark.parametrize("expr", ["0 0 0 * * *", "0 0 0 * * * 2027"])
def test_p4_seconds_or_year_field_has_hint(expr):
    with pytest.raises(CronError, match="seconds and year fields are not supported"):
        Cron(expr)


def test_p4_eight_fields_no_hint():
    with pytest.raises(CronError) as e:
        Cron("* * * * * * * *")
    assert "seconds" not in str(e.value)


def test_p4_tabs_and_runs_of_spaces_separate_fields():
    assert str(Cron("5\t\t4  *   *\t*")) == "5 4 * * *"


# ---- P5 grammar ----

@pytest.mark.parametrize("expr,col", [
    ("1,,2 * * * *", 2),
    ("1, * * * *", 2),
    (",1 * * * *", 0),
    ("1-2-3 * * * *", 3),
    ("1//2 * * * *", 2),
    ("*/2/3 * * * *", 3),
    ("*/ * * * *", 2),
    ("/5 * * * *", 0),
    ("-5 * * * *", 0),
    ("5- * * * *", 2),
    ("*-5 * * * *", 0),
    ("*/x * * * *", 2),
    ("0x10 * * * *", 0),
])
def test_p5_malformed_items(expr, col):
    with pytest.raises(CronError) as e:
        Cron(expr)
    assert e.value.column == col, str(e.value)


def test_p5_leading_zeros():
    assert fields("07 007 0001 01 00").minutes == {7}
    assert fields("07 007 0001 01 00").hours == {7}


def test_p5_huge_number_is_range_error_not_overflow():
    with pytest.raises(CronError, match="out of range"):
        Cron("99999999999999999999999999999999 * * * *")


# ---- P6 ranges ----

@pytest.mark.parametrize("expr,col", [
    ("60 * * * *", 0), ("* 24 * * *", 2), ("* * 0 * *", 4), ("* * 32 * *", 4),
    ("* * * 0 *", 6), ("* * * 13 *", 6), ("* * * * 8", 8),
])
def test_p6_out_of_range(expr, col):
    with pytest.raises(CronError, match="out of range") as e:
        Cron(expr)
    assert e.value.column == col


def test_p6_bounds_inclusive():
    f = fields("0,59 0,23 1,31 1,12 0,7")
    assert f.minutes == {0, 59} and f.hours == {0, 23} and f.doms == {1, 31} and f.months == {1, 12}
    assert f.dows == {0}  # 7 is Sunday too


@pytest.mark.parametrize("expr", ["5-1 * * * *", "* * * * FRI-MON", "* * * DEC-JAN *", "* * * * 7-1"])
def test_p6_reversed_range_rejected_with_hint(expr):
    with pytest.raises(CronError, match="reversed"):
        Cron(expr)


def test_p6_step_zero_rejected():
    with pytest.raises(CronError, match="at least 1"):
        Cron("*/0 * * * *")


def test_p6_step_larger_than_span():
    assert fields("*/90 * * * *").minutes == {0}
    assert fields("10-20/100 * * * *").minutes == {10}


def test_p6_dow_range_through_seven():
    assert fields("* * * * 5-7").dows == {5, 6, 0}
    assert fields("* * * * 0-7").dows == set(range(7))


# ---- P7 value/step ----

def test_p7_value_slash_step_runs_to_field_max():
    assert fields("50/4 * * * *").minutes == {50, 54, 58}
    assert fields("* 20/2 * * *").hours == {20, 22}
    assert fields("* * 25/3 * *").doms == {25, 28, 31}


def test_p7_star_step_starts_at_field_min():
    assert fields("* * */10 * *").doms == {1, 11, 21, 31}
    assert fields("* * * */5 *").months == {1, 6, 11}
    assert fields("* * * * */3").dows == {0, 3, 6}


def test_p7_range_step():
    assert fields("1-10/3 * * * *").minutes == {1, 4, 7, 10}


# ---- P8 names and specials ----

def test_p8_names_any_case_and_in_ranges():
    f = fields("* * * jan-Mar,DEC sun,Fri-sat")
    assert f.months == {1, 2, 3, 12}
    assert f.dows == {0, 5, 6}


@pytest.mark.parametrize("expr,match", [
    ("* * * * MONDAY", "three-letter name 'MON'"),
    ("* * * JANUARY *", "three-letter name 'JAN'"),
    ("* * * * FOO", "unknown day-of-week name"),
    ("MON * * * *", "does not accept names"),
    ("* * * */JAN *", "step must be a number"),
])
def test_p8_bad_names(expr, match):
    with pytest.raises(CronError, match=match):
        Cron(expr)


def test_p8_sun_as_range_end_is_seven():
    assert fields("* * * * MON-SUN").dows == set(range(7))
    assert fields("* * * * FRI-sun").dows == {5, 6, 0}
    assert fields("* * * * SUN-SUN").dows == {0}
    assert fields("* * * * SUN-TUE").dows == {0, 1, 2}
    with pytest.raises(CronError, match="reversed"):
        Cron("* * * * MON-0")  # only the name gets the end-of-week reading


def test_p8_question_mark_only_in_day_fields():
    assert fields("0 0 ? * MON").dom_star is True
    with pytest.raises(CronError, match="only allowed in the day fields"):
        Cron("? * * * *")


def test_p8_specials():
    f = fields("0 0 L * 5L,1#2,FRI#5,7#1")
    assert f.dom_last is True and f.doms == set()
    assert f.dow_nth == {(5, -1), (1, 2), (5, 5), (0, 1)}


@pytest.mark.parametrize("expr", [
    "0 0 * * 1#0", "0 0 * * 1#6", "0 0 * * 1#", "0 0 * * #1", "0 0 * * 1#1/2", "0 0 * * 1-2#1",
    "0 0 L/2 * *", "0 0 L-3 * *", "0 0 LW * *", "0 0 * * L", "0 0 1#1 * *", "1#1 * * * *", "0 0 * * 8L",
])
def test_p8_bad_specials(expr):
    with pytest.raises(CronError):
        Cron(expr)


# ---- P9 macros ----

@pytest.mark.parametrize("macro,expanded", [
    ("@yearly", "0 0 1 1 *"), ("@annually", "0 0 1 1 *"), ("@monthly", "0 0 1 * *"),
    ("@weekly", "0 0 * * 0"), ("@daily", "0 0 * * *"), ("@midnight", "0 0 * * *"), ("@hourly", "0 * * * *"),
    ("@DAILY", "0 0 * * *"), ("  @Hourly\n", "0 * * * *"),
])
def test_p9_macros(macro, expanded):
    assert Cron(macro) == Cron(expanded)


@pytest.mark.parametrize("expr,match", [
    ("@reboot", "no time"), ("@every 5m", "nothing may follow"), ("@daily *", "nothing may follow"),
    ("@", "unknown macro"), ("@fortnightly", "unknown macro"), ("0 @daily", "only allowed at the start"),
])
def test_p9_bad_macros(expr, match):
    with pytest.raises(CronError, match=match):
        Cron(expr)


# ---- P10 canonical form ----

@pytest.mark.parametrize("expr,canon", [
    ("*/15 9-17 * * MON-FRI", "0,15,30,45 9-17 * * 1-5"),
    ("0 0 1,2,3,4,10 * *", "0 0 1-4,10 * *"),
    ("0 0 * * 7", "0 0 * * 0"),
    ("0 0 * * SUN,SAT", "0 0 * * 0,6"),
    ("0 0 1-31 * MON", "0 0 1-31 * 1"),    # restricted full DOM keeps the OR rule: must not print as '*'
    ("0 0 */2 * MON", "0 0 */2 * 1"),      # starred step keeps its star: the AND rule (D1)
    ("0 0 */2,4 * MON", "0 0 */2,4 * 1"),
    ("0 0 ? * MON", "0 0 * * 1"),
    ("0 0 * * 0-6", "0 0 * * 0-6"),        # every weekday, but restricted: it must not print as '*'
])
def test_p10_canonical(expr, canon):
    assert str(Cron(expr)) == canon


def test_p10_canonical_reparses_to_same_schedule():
    for expr in ["*/7 */5 */3 */4 */2", "0 0 */31,5 * 1", "1 2 L 2 5L,1#3", "0 0 * * */7,3"]:
        c = Cron(expr)
        assert Cron(str(c)) == c, expr


# ---- every error, pinned: message, column and the expression the caret is drawn under (P1-P9) ----

ERRORS = [  # (expression, message, 0-based column or None)
    ("0 0 * * FUNDAY", "unknown day-of-week name 'FUNDAY'", 8),
    ("0 0 * * FOO", "unknown day-of-week name 'FOO'", 8),
    ("60 * * * *", "minute value 60 is out of range 0-59", 0),
    ("0 0 * * 8#1", "day-of-week value 8 is out of range 0-7", 8),
    ("0 0 * * 8L", "day-of-week value 8 is out of range 0-7", 8),
    ("0 0 * JANUARY *", "use the three-letter name 'JAN', not 'JANUARY'", 6),
    ("0 0 * * MONDAY", "use the three-letter name 'MON', not 'MONDAY'", 8),
    ("0 0 * * MO", "unknown day-of-week name 'MO'", 8),
    ("0 0 * * XYZW", "unknown day-of-week name 'XYZW'", 8),
    ("X * * * *", "minute does not accept names: 'X'", 0),
    ("1-x * * * *", "minute does not accept names: 'x'", 2),
    ("0 0 L/2 * *", "day-of-month does not accept names: 'L'", 4),
    ("0 0 * * 1x", "bad day-of-week value '1x'", 8),
    ("0 0 * * xL", "unknown day-of-week name 'x'", 8),
    ("0 0 1#2 * *", "'#' is only allowed in day-of-week", 5),
    ("0 0 * * 1-2#3", "'d#k' cannot have a range or a step", 8),
    ("0 0 * * 1/2#3", "'d#k' cannot have a range or a step", 8),
    ("0 0 * * 1#", "'#' needs a week number 1-5 after it", 10),
    ("0 0 * * 1#x", "'#' needs a week number 1-5 after it", 10),
    ("0 0 * * MON#2#3", "'#' needs a week number 1-5 after it", 12),
    ("0 0 * * 1#6", "week number 6 is out of range 1-5", 10),
    ("0 0 * * 1#0", "week number 0 is out of range 1-5", 10),
    ("*/2/3 * * * *", "only one '/' is allowed in an item", 3),
    ("1/ * * * *", "missing step after '/'", 2),
    ("*/x * * * *", "step must be a number, not 'x'", 2),
    ("*/0 * * * *", "step must be at least 1", 2),
    ("? * * * *", "'?' is only allowed in the day fields", 0),
    ("-5 * * * *", "missing value in minute", 0),
    ("0 0 * * 1-", "missing value in day-of-week", 10),
    ("1-2-3 * * * *", "only one '-' is allowed in a range", 3),
    ("5-1 * * * *", "range 5-1 is reversed; ranges do not wrap, write it as two parts (for example 5-59,0-1)", 0),
    ("0 0 * * FRI-MON", "range FRI-MON is reversed; ranges do not wrap, write it as two parts (for example FRI-7,0-MON)",
     8),
    ("1,,2 * * * *", "empty item in minute", 2),
    (",1 * * * *", "empty item in minute", 0),
    ("0 0 * * 1,,2", "empty item in day-of-week", 10),
    ("0 0 * * *\x00", "character 'U+0000' is not allowed", 9),
    ("0 0 * * * ٣", "character '٣' is not allowed", 10),
    ("0 0 * * *​", "character 'U+200B' is not allowed", 9),
    ("", "expression is empty", None),
    (" \t\r\n", "expression is empty", None),
    ("@daily 0", "nothing may follow the macro @daily", 7),
    ("@reboot", "@reboot has no time, so it has no next run", 0),
    ("@weekly2", "unknown macro '@weekly2'", 0),
    ("0 @ * * *", "'@' is only allowed at the start of a macro", 2),
    ("* * * *", "expected 5 fields, got 4", None),
    ("* * * * * *", "expected 5 fields, got 6 (seconds and year fields are not supported)", 10),
    ("* * * * * * *", "expected 5 fields, got 7 (seconds and year fields are not supported)", 10),
    ("* * * * * * * *", "expected 5 fields, got 8", 10),
    (" \t0 0 * * FUNDAY\r\n", "unknown day-of-week name 'FUNDAY'", 10),  # columns count the trimmed edges too
]


@pytest.mark.parametrize("expr, message, column", ERRORS)
def test_every_error_message_and_column(expr, message, column):
    with pytest.raises(CronError) as e:
        parse_fields(expr)
    err = e.value
    assert (err.message, err.column, err.expression) == (message, column, expr)
    assert str(err) == message + ("" if column is None else f" (column {column + 1})")


def test_too_long_carries_no_expression_or_column():
    with pytest.raises(CronError) as e:
        parse_fields("1" * 1025)
    assert (e.value.message, e.value.expression, e.value.column) == ("expression is longer than 1024 characters", "",
                                                                     None)
    assert e.value.caret() == ""


def test_caret_lines_up_under_the_column_with_tabs_and_line_ends_shown_as_spaces():
    with pytest.raises(CronError) as e:
        parse_fields(" \t0\t0 * * FUNDAY\r\n")
    assert e.value.caret() == "    0 0 * * FUNDAY  \n  " + " " * 10 + "^"


def test_caret_needs_an_expression_a_column_and_at_most_200_characters():
    assert CronError("bad", column=3).caret() == ""                    # no expression to draw
    assert CronError("bad", "0 0 * * x").caret() == ""                 # no column
    long_ok = "0 " + " " * 191 + "0 * * x"                             # 200 characters
    assert len(long_ok) == 200
    assert CronError("bad", long_ok, 199).caret() == f"  {long_ok}\n  {' ' * 199}^"
    assert CronError("bad", long_ok + " ", 199).caret() == ""         # 201 characters: too wide to be useful
    assert str(CronError("plain")) == "plain" and CronError("plain").message == "plain"


@pytest.mark.parametrize("expr, canon", [
    ("0 0 * * 0-6", "0 0 * * 0-6"),         # restricted day-of-week that happens to be every day: stays restricted
    ("0 0 1-31 * MON", "0 0 1-31 * 1"),
    ("0 0 1,2 * *", "0 0 1,2 * *"),
    ("0 0 1,2,3 * *", "0 0 1-3 * *"),
    ("0 0 L,1-3 * *", "0 0 1-3,L * *"),
    ("0 0 * * 5L,1#2,0", "0 0 * * 0,1#2,5L"),
])
def test_p10_canonical_plain_day_fields(expr, canon):
    assert str(Cron(expr)) == canon


@pytest.mark.parametrize("expr, canon", [
    ("0 0 */2,L * *", "0 0 */2,L * *"),                       # 'L' is written in capitals
    ("0 0 * * 5L,5#1,1#5", "0 0 * * 1#5,5#1,5L"),              # by weekday, then k-th before last
    ("0 0 * * 5#2,5L,5#1", "0 0 * * 5#1,5#2,5L"),
    ("0 0 */30 * MON", "0 0 */30 * 1"),                        # days 1 and 31
    ("0 0 */31 * MON", "0 0 */31 * 1"),                        # day 1 only: the largest step that still means 'day 1'
    ("0 0 *,2 * MON", "0 0 * * 1"),
    ("0 0 */2,2 * MON", "0 0 */2,2 * 1"),
    ("0 0 */3,2-4 * MON", "0 0 */3,2,3 * 1"),                  # 4 is already in */3
])
def test_p10_canonical_star_day_fields_and_specials(expr, canon):
    assert str(Cron(expr)) == canon
    assert Cron(canon) == Cron(expr)
