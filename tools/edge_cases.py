#!/usr/bin/env python3
"""Generate docs/edge-cases.md: every edge case, its SPEC rule, the tests that cover it, handled or not.

    python tools/edge_cases.py              # write docs/edge-cases.md
    python tools/edge_cases.py --check      # exit 1 if docs/edge-cases.md is not what this would write now
    option: --python PY (the Python that has pytest; default .venv's if it exists, else this one)

The list of cases below is written by hand, because calling something an edge case is a judgement. Everything else
is read from the repository each time the table is made, and the script stops (exit 1) if any of it does not hold:

- each test is found in pytest's own list of node ids (`pytest --collect-only`), so a renamed or deleted test
  breaks the build instead of leaving a dead reference; a selector that ends in `[...` picks parametrized cases
  by the start of their id, and one naming a whole parametrized test shows how many cases it has;
- each rule id exists in SPEC.md, and every rule in SPEC.md is named by at least one row;
- a row marked handled names at least one test.

tools/check_claims.py (run in CI) regenerates the table and fails if docs/edge-cases.md differs.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = "docs/edge-cases.md"
HANDLED = "handled"

# (edge case, SPEC rules, tests as file::name or file::name[start of a parametrized id, status)
# status is HANDLED or "not handled: <why>"; "-" as the rule marks an input check that SPEC does not number.
CASES = [
    # ---- P: parsing ----
    ("A value that is not a string (None, bytes, a list, a number)", "P1",
     ["test_parse.py::test_p1_non_str_is_type_error", "test_mutation_followup.py::test_p1_type_error_names_the_type"],
     HANDLED + ": TypeError naming the type"),
    ("Any text at all: random bytes, any Unicode, cron-shaped noise, one edit away from a valid expression", "P1",
     ["test_properties.py::test_p1_any_text_parses_or_raises_cron_error",
      "test_properties.py::test_p1_cron_shaped_noise_parses_or_raises_cron_error", "test_fuzz.py::test_random_bytes",
      "test_fuzz.py::test_any_unicode_text", "test_fuzz.py::test_cron_shaped_noise",
      "test_fuzz.py::test_one_edit_away_from_a_valid_expression"],
     HANDLED + ": parses, or raises CronError with a column, within a time limit"),
    ("Every error message, with the column it points at", "P1-P9",
     ["test_parse.py::test_every_error_message_and_column", "test_mutation_followup.py::test_p1_first_offending_column"],
     HANDLED),
    ("An expression over 1024 characters, up to 1 MB (commas, spaces, no spaces, 10,000 fields)", "P2",
     ["test_parse.py::test_p2_over_1024_rejected_before_anything_else",
      "test_hostile.py::test_megabyte_expression_rejected_fast"],
     HANDLED + ": rejected before any other work (1 MB in under 50 ms)"),
    ("Exactly 1024 characters; the longest legal expression (145 list items)", "P2",
     ["test_parse.py::test_p2_exactly_1024_is_parsed", "test_hostile.py::test_longest_legal_expression_parses_fast"],
     HANDLED),
    ("Non-ASCII digits (Arabic-Indic, fullwidth, ½), NUL, a zero-width space, a combining accent, `+5`, `0.5`, "
     "`;rm`", "P3",
     ["test_parse.py::test_p3_disallowed_characters",
      "test_parse.py::test_p3_values_are_ascii_digits_even_without_the_character_check"],
     HANDLED + ": rejected with the column (int() would read those digits)"),
    ("Pathological shapes: 1 MB of commas, spaces or stars, 10,000 fields, 511 list items, 400 nested steps or "
     "ranges, 300-digit numbers, steps and week numbers, only separators, a right-to-left override, a lone "
     "surrogate, a zero-width joiner inside a number, letters that change length when upper-cased (`İ`, `ß`, "
     "`ﬀ`)", "P1, P2, P3",
     ["test_fuzz.py::test_pathological_shapes"],
     HANDLED + ": parses (and the canonical form parses back the same) or raises CronError with a column inside "
     "the text, never another exception, in under 0.1 s"),
    ("A newline inside the expression; spaces, tabs, CR and LF at either end", "P3",
     ["test_parse.py::test_p3_newline_inside_reports_its_column",
      "test_parse.py::test_p3_edge_whitespace_is_ignored_and_columns_still_point_at_the_original"],
     HANDLED),
    ("Empty or blank expression, fewer than 5 fields", "P4",
     ["test_parse.py::test_p4_empty", "test_parse.py::test_p4_too_few_fields"],
     HANDLED + ": rejected"),
    ("6 or 7 fields: a seconds or year field (Quartz, AWS EventBridge); 8 fields", "P4",
     ["test_parse.py::test_p4_seconds_or_year_field_has_hint", "test_parse.py::test_p4_eight_fields_no_hint"],
     "not handled: rejected with a hint; seconds and year fields are out of scope (SPEC)"),
    ("Tabs and runs of spaces between fields", "P4",
     ["test_parse.py::test_p4_tabs_and_runs_of_spaces_separate_fields"], HANDLED),
    ("Malformed items: `1,,2`, `1,`, `,1`, `1-2-3`, `1//2`, `*/2/3`, `*/`, `/5`, `-5`, `5-`, `*-5`, `*/x`, "
     "`0x10`", "P5",
     ["test_parse.py::test_p5_malformed_items"],
     HANDLED + ": rejected with the column"),
    ("Leading zeros (`07`, `0001`)", "P5", ["test_parse.py::test_p5_leading_zeros"], HANDLED),
    ("A number with 32 digits", "P5",
     ["test_parse.py::test_p5_huge_number_is_range_error_not_overflow"],
     HANDLED + ": an out-of-range error, never an overflow"),
    ("Out of range: minute 60, hour 24, day 0 and 32, month 0 and 13, weekday 8; the bounds themselves", "P6",
     ["test_parse.py::test_p6_out_of_range", "test_parse.py::test_p6_bounds_inclusive"], HANDLED),
    ("Weekday 7 is Sunday; `5-7`, `0-7`", "P6",
     ["test_parse.py::test_p6_dow_range_through_seven", "test_parse.py::test_p6_bounds_inclusive"], HANDLED),
    ("Reversed or wrapping ranges: `5-1`, `FRI-MON`, `DEC-JAN`, `7-1`", "P6",
     ["test_parse.py::test_p6_reversed_range_rejected_with_hint"],
     "not handled: rejected with a hint, because crons disagree on wrapping (write `FRI-7,0-MON`)"),
    ("Step 0", "P6", ["test_parse.py::test_p6_step_zero_rejected"], HANDLED + ": rejected"),
    ("A step larger than the field (`*/90` minutes, `10-20/100`)", "P6",
     ["test_parse.py::test_p6_step_larger_than_span"], HANDLED + ": just the first value"),
    ("`a/n` runs to the field's end, `*/n` from its start, `a-b/n`", "P7",
     ["test_parse.py::test_p7_value_slash_step_runs_to_field_max",
      "test_parse.py::test_p7_star_step_starts_at_field_min", "test_parse.py::test_p7_range_step"], HANDLED),
    ("Month and day names in any case, in ranges and lists", "P8",
     ["test_parse.py::test_p8_names_any_case_and_in_ranges"], HANDLED),
    ("`MONDAY`, `JANUARY`, unknown names, a name in a number-only field, a name as a step", "P8",
     ["test_parse.py::test_p8_bad_names"], HANDLED + ": rejected, with a hint for the long names"),
    ("`MON-SUN` (the whole week), `FRI-sun`, `SUN-SUN`; `MON-0` stays reversed", "P8",
     ["test_parse.py::test_p8_sun_as_range_end_is_seven"], HANDLED),
    ("`?` in a day field (the same as `*`), and outside one", "P8, D1",
     ["test_parse.py::test_p8_question_mark_only_in_day_fields", "test_days.py::test_d1_question_mark_is_star"],
     HANDLED),
    ("`L`, `5L`, `1#2`, `FRI#5`, `7#1`", "P8", ["test_parse.py::test_p8_specials"], HANDLED),
    ("Bad specials: `1#0`, `1#6`, `1#`, `#1`, `1#1/2`, `1-2#1`, `L/2`, `L` as a weekday, `8L`, `#` outside "
     "day-of-week", "P8",
     ["test_parse.py::test_p8_bad_specials[0 0 * * 1#", "test_parse.py::test_p8_bad_specials[0 0 * * #1]",
      "test_parse.py::test_p8_bad_specials[0 0 * * 1-2#1]",
      "test_parse.py::test_p8_bad_specials[0 0 L/2 * *]", "test_parse.py::test_p8_bad_specials[0 0 * * L]",
      "test_parse.py::test_p8_bad_specials[0 0 * * 8L]", "test_parse.py::test_p8_bad_specials[0 0 1#1 * *]",
      "test_parse.py::test_p8_bad_specials[1#1 * * * *]"],
     HANDLED + ": rejected"),
    ("`W` (nearest weekday, as `LW`) and `L-3` (days before the last)", "P8",
     ["test_parse.py::test_p8_bad_specials[0 0 LW * *]", "test_parse.py::test_p8_bad_specials[0 0 L-3 * *]"],
     "not handled: rejected; out of scope (SPEC)"),
    ("Macros `@yearly` to `@hourly`, any case, with spaces around", "P9", ["test_parse.py::test_p9_macros"],
     HANDLED),
    ("`@reboot`", "P9", ["test_parse.py::test_p9_bad_macros[@reboot"],
     "not handled: rejected, because it has no time and so no next run"),
    ("`@every 5m`, a macro followed by fields, an unknown macro, a macro after a field", "P9",
     ["test_parse.py::test_p9_bad_macros[@every", "test_parse.py::test_p9_bad_macros[@daily *",
      "test_parse.py::test_p9_bad_macros[@-", "test_parse.py::test_p9_bad_macros[@fortnightly",
      "test_parse.py::test_p9_bad_macros[0 @daily"],
     HANDLED + ": rejected"),
    ("Canonical form: lists merged into ranges, names to numbers, `7` to `0`; `1-31` and `0-6` must not print "
     "as `*`, and `*/2` keeps its star", "P10",
     ["test_parse.py::test_p10_canonical", "test_parse.py::test_p10_canonical_plain_day_fields",
      "test_parse.py::test_p10_canonical_star_day_fields_and_specials"], HANDLED),
    ("The canonical form parses back to the same schedule", "P10",
     ["test_parse.py::test_p10_canonical_reparses_to_same_schedule", "test_properties.py::test_p10_canonical_round_trip"],
     HANDLED),
    # ---- D: days ----
    ("Both day fields restricted: day-of-month OR day-of-week (`0 0 1,15 * MON`)", "D2",
     ["test_days.py::test_d2_or_rule_when_both_restricted"], HANDLED),
    ("One day field is `*`: both must match", "D3",
     ["test_days.py::test_d3_and_rule_when_dom_is_star", "test_days.py::test_d3_and_rule_when_dow_is_star"], HANDLED),
    ("A starred step counts as `*`: `0 0 */2 * MON` is odd-dated Mondays only, as crond runs it (croniter and "
     "cronie's own cronnext answer otherwise)", "D1",
     ["test_days.py::test_d1_starred_step_counts_as_star_so_and_applies",
      "test_explain_check.py::test_check_star_step_and_rule"],
     HANDLED + ", and `check` warns about it"),
    ("`1-31` matches every day but is restricted, so the OR rule applies", "D1",
     ["test_days.py::test_d1_full_range_is_not_star"], HANDLED),
    ("`L` is the 28th, 29th, 30th or 31st; `L` with a weekday is OR", "D4",
     ["test_days.py::test_d4_last_day_of_month", "test_days.py::test_d4_last_with_or_rule"], HANDLED),
    ("`1#5` in a month with four Mondays (no day); `4L` on the last day; `2#1` on the 1st; `#` counts as "
     "restricted", "D5",
     ["test_days.py::test_d5_nth_and_last_weekday", "test_days.py::test_d5_nth_counts_as_restricted_dow"], HANDLED),
    ("Leap years: 2000 and 2024 yes, 1900 and 2100 no; a forged 29 February 2100 is refused by the checker", "D6",
     ["test_days.py::test_d6_gregorian_leap_years", "test_certify.py::test_v4_leap_february_in_the_checker"],
     HANDLED),
    ("Day rules in all 12 months of random years 1-9999, against the oracle and the checker", "D1-D6",
     ["test_properties.py::test_day_rules_match_oracle_for_every_month_of_a_year",
      "test_certify.py::test_v4_reader_and_day_rules_agree_with_the_engine"], HANDLED),
    # ---- T: time zones ----
    ("A fixed-offset zone (UTC, +05:45): no DST at all", "T1",
     ["test_dst.py::test_dst_cases[T1:", "test_hostile.py::test_fixed_offset_tzinfo"], HANDLED),
    ("A run time inside a DST gap: 02:30 in New York on 14 March 2027, London's 01:00-01:59", "T2",
     ["test_dst.py::test_dst_cases[T2 shift:", "test_dst.py::test_dst_cases[T2: London"],
     HANDLED + ": runs once, right after the gap (cron(8))"),
    ("The same with `gap=skip`", "T2", ["test_dst.py::test_dst_cases[T2 skip:"], HANDLED + ": no run"),
    ("Several runs inside a gap, and the real run at the gap's end", "T2, T4",
     ["test_dst.py::test_dst_cases[T2/T4:"], HANDLED + ": one run"),
    ("A run time inside a DST overlap: 01:30 in New York on 7 November 2027", "T3",
     ["test_dst.py::test_dst_cases[T3 first:"], HANDLED + ": the first pass only (cron(8))"),
    ("The same with `overlap=all`: both passes, an hour apart, interleaved in real-time order", "T3, T4",
     ["test_dst.py::test_dst_cases[T3 all:", "test_explain_check.py::test_check_new_york_overlap_all"], HANDLED),
    ("The second pass of an overlap carries `fold=1`", "N3", ["test_dst.py::test_n3_fold_is_set_on_second_pass"],
     HANDLED),
    ("A start time inside the repeated hour, between the two passes", "N1, T3",
     ["test_dst.py::test_after_inside_second_pass_still_finds_later_second_pass_runs"], HANDLED),
    ("30-minute DST (Lord Howe): its gap and its overlap", "T5",
     ["test_dst.py::test_dst_cases[T5: Lord Howe", "test_explain_check.py::test_check_lord_howe_half_hour"], HANDLED),
    ("A midnight that does not exist (Santiago, 5 September 2027)", "T5",
     ["test_dst.py::test_dst_cases[T5: Santiago"], HANDLED + ": the midnight job runs at 01:00"),
    ("A whole calendar day skipped (Apia, 30 December 2011)", "T5, T4",
     ["test_dst.py::test_dst_cases[T5: Apia", "test_certify.py::test_v1_apia_skipped_day"], HANDLED),
    ("Negative DST (Dublin, whose winter time is the DST offset in tzdata)", "T5",
     ["test_dst.py::test_dst_cases[T5: Dublin"], HANDLED),
    ("A gap that ends on a second, not a minute (Monrovia, 7 January 1972, at 00:44:30)", "T2, V4",
     ["test_certify.py::test_v2_a_gap_that_ends_on_a_second",
      "test_cli.py::test_c2_seconds_count_in_a_gap_that_ends_on_a_second",
      "test_mutation_followup.py::test_v4_gap_ends_to_the_second_from_any_minute_of_the_gap",
      "test_api.py::test_transitions_bisect_to_the_second"], HANDLED),
    ("Every DST case above, walked backwards with `prev()`", "N1, T2, T3, T5",
     ["test_dst.py::test_dst_cases_backwards"], HANDLED),
    ("Run times strictly increasing through a year of DST changes (4 zones, 3 policies)", "T4",
     ["test_dst.py::test_t4_strictly_increasing_through_a_whole_year_of_transitions"], HANDLED),
    ("Any IANA zone, start times near real DST changes 1975-2095, all four policies, against the minute-by-minute "
     "oracle", "T1-T5",
     ["test_properties.py::test_next_matches_oracle_near_dst_changes",
      "test_properties.py::test_prev_matches_oracle_near_dst_changes",
      "test_properties.py::test_any_zone_daily_job_runs_once_per_local_day"], HANDLED),
    ("Zone offsets with seconds (many zones before 1973)", "T5",
     ["test_certify.py::test_v2_a_gap_that_ends_on_a_second"],
     HANDLED + " by the engine and the checker; the oracle walks whole minutes, so the oracle comparison starts "
     "in 1973"),
    ("Unknown or hostile zone names: `../../../etc/passwd`, `/etc/localtime`, NUL, 5,000 characters, empty", "-",
     ["test_hostile.py::test_bad_zone_names", "test_api.py::test_get_zone"],
     HANDLED + ": ValueError 'unknown time zone'"),
    ("A policy other than shift/skip and first/all; a zone of the wrong type", "-",
     ["test_hostile.py::test_bad_policies", "test_hostile.py::test_zone_of_wrong_type",
      "test_api.py::test_policy_errors_name_the_choices"], HANDLED + ": an error naming the choices"),
    # ---- N: next and previous ----
    ("The start's seconds and microseconds count (`next(10:00:30)` is 10:01)", "N1",
     ["test_hostile.py::test_start_with_seconds_and_microseconds", "test_cli.py::test_c2_from_with_seconds_and_z"],
     HANDLED),
    ("A start given in another zone is the same instant", "N1",
     ["test_hostile.py::test_start_given_in_another_zone_is_the_same_instant"], HANDLED),
    ("A naive datetime (no zone), or not a datetime at all", "N2",
     ["test_hostile.py::test_naive_datetime_is_refused_at_once", "test_hostile.py::test_non_datetime_is_type_error",
      "test_api.py::test_to_instant_errors"], HANDLED + ": refused at once, not on first use"),
    ("Schedules that can never run: `0 0 30 2 *`, `0 0 31 4,6,9,11 *`", "N4",
     ["test_days.py::test_n4_never_fires_detected_without_searching",
      "test_hostile.py::test_never_fires_returns_none_instantly", "test_cli.py::test_never_firing_next_says_so",
      "test_explain_check.py::test_check_never_is_an_error_and_stops_there", "test_cli.py::test_c4_check_exit_codes"],
     HANDLED + ": None without searching (under 10 ms); `check` exits 1"),
    ("A starred step with a weekday that can still run (`0 0 */30 2 MON`)", "N4, D1",
     ["test_days.py::test_n4_starred_step_with_weekday_can_fire"], HANDLED),
    ("Schedules that need a leap year (the fifth Monday of February: 2016, 2044, 2072) or a 28-day February "
     "(`0 0 */21 2 5L`: 2030, 2041, 2047)", "N4, D5",
     ["test_days.py::test_n4_fifth_weekday_in_february_only_in_leap_years",
      "test_feb_shapes.py::test_n4_needs_a_28_day_february", "test_feb_shapes.py::test_n4_needs_a_29_day_february"],
     HANDLED),
    ("29 February runs 8 years apart around 2100", "D6, N6",
     ["test_days.py::test_d6_leap_day_runs_are_eight_years_apart_around_2100"], HANDLED),
    ("The last minute of year 9999 and the first of year 1", "N4",
     ["test_hostile.py::test_end_of_year_9999", "test_hostile.py::test_start_of_year_1",
      "test_cli.py::test_end_of_time_is_quiet"], HANDLED + ": None past the ends of the calendar"),
    ("Zones at UTC+14 and UTC-11 near years 1 and 9999", "N4, V3",
     ["test_hostile.py::test_zones_near_the_ends_of_time_do_not_crash", "test_certify.py::test_v3_the_ends_of_the_calendar"],
     HANDLED),
    ("A DST overlap in the first or the last hour of the calendar (a rule-only zone)", "N4, T3",
     ["test_mutation_followup.py::test_n4_prev_drains_held_runs_at_the_start_of_the_calendar",
      "test_mutation_followup.py::test_n4_next_drains_held_runs_at_the_end_of_the_calendar",
      "test_mutation_followup.py::test_n4_t3_last_and_first_wall_minutes_of_the_calendar_in_an_overlap",
      "test_mutation_last.py::test_n4_t3_only_run_left_is_held_to_the_end_of_the_calendar"], HANDLED),
    ("`next(t) > t`, `prev(t) < t`, nothing between `t` and `next(t)`, `prev(next(t)) <= t`, on any schedule", "N5",
     ["test_properties.py::test_n5_properties_on_any_schedule",
      "test_properties.py::test_sparse_schedule_next_has_nothing_before_it"], HANDLED),
    ("Rare schedules found by jumping months and days, not minutes (`0 0 29 2 *`, `0 0 * 2 1#5`, "
     "`59 23 31 12 5L`)", "N6",
     ["test_hostile.py::test_rare_schedules_are_found_without_minute_scanning",
      "test_fuzz.py::test_search_time_limit_on_any_schedule_zone_and_year"], HANDLED + ": 3 runs in under 0.5 s"),
    ("Every minute, in a DST zone, across a change", "N6, T2",
     ["test_hostile.py::test_dense_schedule_in_dst_zone_is_quick"], HANDLED),
    # ---- C: command line ----
    ("Every command and option: `next`, `prev`, `explain`, `check`, `--gap`, `--overlap`, `--json`, `--certify`",
     "C1",
     ["test_cli.py::test_c1_next_text_output", "test_cli.py::test_c1_prev_json_output",
      "test_cli.py::test_c1_policies_reach_the_engine", "test_cli.py::test_c1_explain",
      "test_cli.py::test_c1_policy_choices", "test_cli.py::test_c1_certify_text_and_json"], HANDLED),
    ("`--from` without an offset is read in `--tz`", "C2",
     ["test_cli.py::test_c2_naive_from_is_read_in_tz", "test_cli.py::test_c2_times_with_and_without_offsets"],
     HANDLED),
    ("`--from` without an offset inside a gap or an overlap", "C2",
     ["test_cli.py::test_c2_naive_from_in_a_gap_is_refused",
      "test_cli.py::test_c2_naive_from_in_an_overlap_names_both_readings"],
     HANDLED + ": refused, naming both readings instead of guessing"),
    ("`--from 2027-02-30`, month 13, hour 24, `+25:00`, `yesterday`, fullwidth digits", "C2",
     ["test_cli.py::test_c2_bad_from", "test_cli.py::test_c2_impossible_dates_say_why",
      "test_cli.py::test_c2_c4_from_errors_are_one_exact_line", "test_cli.py::test_c2_offsets_keep_their_sign_and_minutes"],
     HANDLED + ": a one-line error"),
    ("`-n 0`, `-n 1001`, `-n -1`, `-n 1e3`, a 20-digit `-n`; `-n 1000`", "C3",
     ["test_cli.py::test_c3_n_limits", "test_cli.py::test_c3_n_errors_then_usage", "test_cli.py::test_c3_n_upper_bound_works"],
     HANDLED),
    ("Bad input anywhere on the command line", "C4",
     ["test_cli.py::test_c4_bad_input_never_prints_a_traceback", "test_cli.py::test_c4_parse_error_has_caret_under_the_column",
      "test_fuzz.py::test_cli_any_argv_exits_0_1_or_2_without_traceback",
      "test_parse.py::test_caret_lines_up_under_the_column_with_tabs_and_line_ends_shown_as_spaces"],
     HANDLED + ": exit 2, one line and a caret under the column, never a traceback"),
    ("A closed pipe (`| head -1`), Ctrl-C", "C4",
     ["test_cli.py::test_broken_pipe_is_quiet", "test_mutation_followup.py::test_c4_closed_pipe_stops_quietly_in_process",
      "test_mutation_followup.py::test_c4_ctrl_c_exits_130"], HANDLED + ": quiet, exit 0 and 130"),
    ("`check`: the real dates in the next 2 years when DST moves or merges a job, under each policy", "C5",
     ["test_cli.py::test_c5_check_lists_dst_dates", "test_explain_check.py::test_check_dst_gap_and_overlap_with_policies",
      "test_explain_check.py::test_check_two_years_of_notes_is_capped",
      "test_explain_check.py::test_check_looks_exactly_732_days_ahead"], HANDLED),
    ("`check`: a weekday job in London's changed hour gets no warning (the UK changes clocks on Sundays), nor a job "
     "outside that hour", "C5",
     ["test_explain_check.py::test_check_weekday_job_in_the_changed_hour_is_fine_because_clocks_change_on_sunday",
      "test_explain_check.py::test_check_no_dst_notes_for_jobs_outside_the_changed_hour"], HANDLED),
    ("`check`: the OR rule in effect, a starred step switching to AND, a job that runs less than once a year", "C5",
     ["test_explain_check.py::test_check_or_rule", "test_explain_check.py::test_check_star_step_and_rule",
      "test_explain_check.py::test_check_rare_lists_next_runs"], HANDLED),
    ("A zone offset that lasts less than an hour", "C5", [],
     "not handled by `check`, which finds DST changes by probing every hour; `next`, `prev` and the checker do "
     "not use that probe"),
    # ---- V: the independent checker ----
    ("The checker shares no code with the engine", "V4",
     ["test_certify.py::test_v4_checker_imports_nothing_from_cronproof"], HANDLED + ": a test reads its imports"),
    ("An answer with a run left out, moved by a minute or an hour, or not a run at all", "V1, V5",
     ["test_certify.py::test_v1_a_run_left_out_is_refused",
      "test_certify.py::test_v1_a_run_moved_by_a_minute_or_an_hour_is_refused",
      "test_certify.py::test_v5_the_first_missing_run_is_named"], HANDLED + ": refused, naming the run"),
    ("An answer with runs swapped, repeated, before the start, or without offsets", "V2",
     ["test_certify.py::test_v2_swapped_or_repeated_runs_are_refused",
      "test_certify.py::test_v2_runs_must_be_after_the_start_and_carry_offsets",
      "test_certify.py::test_v5_order_and_count_refusals_name_the_run"], HANDLED + ": refused, naming the run"),
    ("The wrong pass of an overlap, a gap run under the wrong policy", "V1",
     ["test_certify.py::test_v1_other_pass_of_an_overlap_is_refused", "test_certify.py::test_v1_gap_runs_follow_the_policy",
      "test_certify.py::test_v3_the_run_left_out_follows_the_dst_policy"], HANDLED + ": refused"),
    ("Fewer runs than asked for: accepted only if the schedule has no other run in years 1-9999", "V3",
     ["test_certify.py::test_v3_too_short_or_too_long_is_refused",
      "test_certify.py::test_v3_a_short_answer_is_refused_with_the_run_it_left_out",
      "test_certify.py::test_v3_short_answers_name_the_run_left_out_in_any_zone",
      "test_certify.py::test_v3_schedules_that_never_run",
      "test_mutation_followup.py::test_v3_first_day_of_the_calendar_keeps_its_later_minutes"], HANDLED),
    ("A bug in the engine reaches the command line", "V5",
     ["test_certify.py::test_v5_cli_exit_3_when_the_engine_is_wrong"], HANDLED + ": `--certify` exits 3"),
    ("An unreadable answer file, a bad policy or zone, an expression the checker cannot read", "V5",
     ["test_certify.py::test_v5_module_exit_codes", "test_certify.py::test_v5_bad_policy_or_zone_is_refused",
      "test_certify.py::test_v5_unreadable_expressions_are_refused",
      "test_certify.py::test_v5_reader_refusals_say_what_they_could_not_read"], HANDLED + ": exit 2, or refused"),
    # ---- a deliberate difference from cronie ----
    ("A job that runs more often than hourly across a DST change, and a change of more than 3 hours (cronie "
     "leaves its DST rule out for both)", "T2, T5",
     ["test_dst.py::test_dst_cases[T2/T4:", "test_dst.py::test_dst_cases[T5: Apia skipped"],
     "not handled the way cronie does, on purpose: one policy for every job and every change, so a result never "
     "depends on how the fields were written"),
]


class Stale(Exception):
    """The table cannot be made: a test or a rule it names does not exist."""


def spec_rules() -> list:
    text = (ROOT / "SPEC.md").read_text(encoding="utf-8")
    return list(dict.fromkeys(re.findall(r"\*\*([PDTNCV]\d+)\.", text)))


def expand(rules: str) -> list:
    """'T2, V4' or 'D1-D6' -> ['T2', 'V4'] or ['D1', ..., 'D6']; '-' -> []."""
    out = []
    for part in (p.strip() for p in rules.split(",")):
        m = re.fullmatch(r"([PDTNCV])(\d+)-\1(\d+)", part)
        if m:
            out += [f"{m.group(1)}{i}" for i in range(int(m.group(2)), int(m.group(3)) + 1)]
        elif part != "-":
            out.append(part)
    return out


def resolve(selector: str, node_ids: list) -> str:
    """One selector -> how it is shown in the table, checked against pytest's node ids."""
    full = "tests/" + selector
    if "[" in selector:
        hits = [n for n in node_ids if n.startswith(full)]
    else:
        hits = [n for n in node_ids if n == full or n.startswith(full + "[")]
    if not hits:
        raise Stale(f"no collected test matches {full!r}")
    if len(hits) == 1:
        return f"`{hits[0]}`"
    shown = full if "[" not in selector else full + "...]"
    return f"`{shown}` ({len(hits)} cases)"


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def row_count() -> int:
    return len(CASES)


def handled_count() -> int:
    return sum(status.startswith(HANDLED) for _, _, _, status in CASES)


def render(node_ids: list) -> str:
    known = spec_rules()
    named = set()
    lines = []
    for i, (case, rules, tests, status) in enumerate(CASES, 1):
        ids = expand(rules)
        unknown = [r for r in ids if r not in known]
        if unknown:
            raise Stale(f"row {i} names rules that SPEC.md does not have: {unknown}")
        if status.startswith(HANDLED) and not tests:
            raise Stale(f"row {i} is marked handled but names no test")
        named.update(ids)
        shown = "<br>".join(resolve(t, node_ids) for t in tests) or "none"
        lines.append(f"| {i} | {_cell(case)} | {rules} | {_cell(shown)} | {_cell(status)} |")
    missing = [r for r in known if r not in named]
    if missing:
        raise Stale(f"SPEC rules named by no row: {missing}")
    head = [
        "# Edge cases",
        "",
        f"Generated by `python tools/edge_cases.py` from [SPEC.md](../SPEC.md) and the {len(node_ids)} tests that "
        "`pytest --collect-only` lists. Do not edit by hand: CI regenerates this table (`python "
        "tools/check_claims.py`) and fails if it differs, or if a test named here is renamed or removed.",
        "",
        f"{row_count()} edge cases: {handled_count()} handled, {row_count() - handled_count()} not handled (each "
        f"with the reason). Every rule in SPEC.md ({', '.join(_runs(known))}) is named by at least one row. A test "
        "shown with a case count is parametrized; `...]` picks the cases whose id starts that way.",
        "",
        "| # | Edge case | Rule | Tests (pytest node ids) | Status |",
        "| --- | --- | --- | --- | --- |",
    ]
    return "\n".join(head + lines) + "\n"


def _runs(rules: list) -> list:
    """['P1', 'P2', 'P3', 'D1'] -> ['P1-P3', 'D1'] for the header line."""
    out, start, prev = [], None, None
    for r in rules + [None]:
        if r and prev and r[0] == prev[0] and int(r[1:]) == int(prev[1:]) + 1:
            prev = r
            continue
        if start:
            out.append(start if start == prev else f"{start}-{prev}")
        start = prev = r
    return out


def main(argv=None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from check_claims import FactError, collect_tests, default_python

    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--check", action="store_true", help=f"fail if {OUT} is not what this would write")
    p.add_argument("--python", default=None)
    args = p.parse_args(argv)
    try:
        text = render(collect_tests(args.python or default_python()))
    except (Stale, FactError) as e:
        print(f"edge_cases: {e}", file=sys.stderr)
        return 1
    path = ROOT / OUT
    if args.check:
        same = path.is_file() and path.read_text(encoding="utf-8").replace("\r\n", "\n") == text
        print(f"{OUT}: {'up to date' if same else 'STALE (run python tools/edge_cases.py)'}")
        return 0 if same else 1
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUT}: {row_count()} edge cases ({handled_count()} handled)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
