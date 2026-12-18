# cronproof

**Cron schedules that stay right when the clocks change.** A cron expression parser and scheduler for Python and the
command line: parse, explain, next and previous run times in any IANA time zone, and a `check` command that tells you
on which real dates DST will move or merge your job. Its behaviour is written down first in [SPEC.md](SPEC.md) and
checked against a brute-force oracle that walks time one minute at a time.

**Demo video:** [docs/demo.mp4](docs/demo.mp4) (74 seconds, every output in it captured live from the CLI).

**Discipline: Precision.** Code Olympics Winter Championship 2026. Everything in this repository was written during the
event window (18 to 21 December 2026); the commit history shows the build.

## Run the tests (one command)

```sh
git clone https://github.com/swiftbotlabs/cronproof && cd cronproof
./test.sh
```

`test.sh` makes a local virtualenv in `.venv`, installs the package with its test extras (pytest, hypothesis) and
runs the whole suite: about 270 tests in under a minute. Extra arguments go to pytest (`./test.sh -k dst -v`).
Needs Python 3.10 or newer. On Windows, or if you prefer doing it by hand:

```sh
python -m venv .venv && .venv/bin/pip install -e ".[test]" && .venv/bin/python -m pytest
```

For a longer random run (10x the property-test examples, fresh random seeds each time):
`CRONPROOF_DEEP=1 ./test.sh`.

## Why this exists

Most cron bugs are not parsing bugs. They happen twice a year:

```console
$ cronproof next "30 2 * * *" --tz America/New_York --from 2027-03-13T00:00 -n 3
2027-03-13T02:30:00-05:00
2027-03-14T03:00:00-04:00     <- 02:30 does not exist that night; the job still runs, once, right after the jump
2027-03-15T02:30:00-04:00

$ cronproof next "0,40 1 * * *" --tz America/New_York --from 2027-11-07T00:00-04:00 --overlap all -n 4
2027-11-07T01:00:00-04:00
2027-11-07T01:40:00-04:00
2027-11-07T01:00:00-05:00     <- 01:00-01:59 happens twice; with --overlap all both passes run, in real-time order
2027-11-07T01:40:00-05:00

$ cronproof next "0 0 * * *" --tz America/Santiago --from 2027-09-04T12:00 -n 2
2027-09-05T01:00:00-03:00     <- Chile skips midnight itself on the spring day
2027-09-06T00:00:00-03:00
```

and the rest come from a rule almost nobody remembers (day-of-month and day-of-week are OR-ed, unless one of them
starts with `*`):

```console
$ cronproof explain "0 0 1,15 * MON"
At 00:00 on days 1 and 15 of the month, and also on every Monday
canonical: 0 0 1,15 * 1

$ cronproof explain "0 0 */2 * MON"
At 00:00 on every 2nd day of the month (1, 3, 5, ..., 31), but only when that day is Monday
canonical: 0 0 */2 * 1

$ cronproof check "*/30 1 * * *" --tz Europe/London --from 2027-01-01T00:00Z
warning: 2027-03-28: 01:00-01:59 does not exist in Europe/London (clocks go forward); the runs at 01:00, 01:30 happen once, at 02:00
warning: 2027-10-31: 01:00-01:59 happens twice in Europe/London (clocks go back); the runs at 01:00, 01:30 each happen once, on the first pass
...
```

`check` only reports what really happens: `30 1 * * 1-5` in London gets no warning, because the UK changes its clocks
on Sundays.

## Command line

```
cronproof next    EXPR [--tz ZONE] [--from TIME] [-n N] [--gap shift|skip] [--overlap first|all] [--json]
cronproof prev    EXPR  (same options)
cronproof explain EXPR
cronproof check   EXPR [--tz ZONE] [--from TIME] [--gap ...] [--overlap ...] [--json]
```

- `--from` is ISO 8601 (`2027-03-14T02:30`, `2027-03-14T02:30:00+01:00`, `...Z`) or `now` (default). A time
  without an offset is read in `--tz`. If that wall time does not exist, or exists twice, the command stops and names
  the two possible offsets instead of guessing.
- `-n` is 1 to 1000. Exit codes: 0 success, 1 `check` found a schedule that can never run, 2 bad input. Errors are
  one line on stderr with a caret under the bad column. No input prints a Python traceback (tested).
- Install it with `pip install -e .` or run it as `python -m cronproof` from a checkout.

## Library

```python
from datetime import datetime, timezone
from cronproof import Cron, CronError

job = Cron("30 2 * * *", tz="America/New_York")          # gap="shift", overlap="first" by default
job.next(datetime(2027, 3, 13, 12, tzinfo=timezone.utc))  # 2027-03-14 03:00-04:00
job.prev(...), job.iter(start), job.iter(start, reverse=True), job.take(start, 10)
job.matches(datetime(2027, 3, 15, 2, 30))                  # wall-clock match, no DST involved
job.can_fire                                               # False for "0 0 30 2 *"
str(job)                                                   # canonical form: "30 2 * * *"
```

Times you pass in must be timezone-aware (a naive datetime raises `ValueError`: it has no single instant). Results
are aware datetimes in the schedule's zone, with `fold=1` on the second pass of an overlap. One Python pitfall: two
aware datetimes in the same `ZoneInfo` are compared and subtracted by wall time, ignoring `fold`. Convert to UTC
before comparing results across a DST change (`tests/test_dst.py::test_n3_fold_is_set_on_second_pass` shows it).

## How it is tested

1. **The spec came first.** [SPEC.md](SPEC.md) was the first commit. Every rule has an id (`P3`, `D1`, `T2`, `N4`,
   `C2`...), and the tests name the rules they check, so `grep -rn "T2" tests/` lists the evidence for a rule.
   Expected values in the table tests were worked out by hand from calendars and the zones' published rules, not
   copied from the program's output.
2. **A brute-force oracle** ([tests/oracle.py](tests/oracle.py)) re-implements the day rules and the DST rules in the
   most direct way possible: walk real time one UTC minute at a time, read the wall clock, and apply the spec's
   sentences. It shares no search or DST code with the engine.
3. **Property tests** ([tests/test_properties.py](tests/test_properties.py), Hypothesis) generate random valid
   expressions from the grammar, random zones (all 400+ IANA zones, weighted towards 17 zones with unusual DST), and
   start times that are mostly within 36 hours of a real DST change between 1975 and 2095. For each case the engine's
   `next` and `prev` sequences over a 60-hour window must equal the oracle's exactly, under all four gap/overlap
   policies. Other properties: `next(t) > t`, `prev(next(t)) <= t`, no run is skipped before `next(t)`, the day rules
   match the oracle for all 12 months of random years in 1..9999, the canonical form re-parses to the same schedule,
   and any text at all either parses or raises `CronError`.
4. **Planted bugs.** `python3 tools/plant_bugs.py` copies the code, plants one realistic bug at a time (25 of them:
   overlap on the wrong pass, the gap read with the wrong offset, the Vixie `*/2` rule, `L` always the 31st,
   leap years forgotten, `>=` instead of `>`, wall-clock instead of real-time ordering, ...) and checks that the
   suite fails for each one. Result on the submitted code: **25 of 25 caught** (see the run log in
   [docs/plant_bugs.txt](docs/plant_bugs.txt)). `tests/test_plant_bugs_list.py` keeps the list in step with the code.
   The first run of this tool found a real hole: a last-weekday bug (`4L` when the last Thursday is the 31st)
   survived, so a test for it and an exhaustive day-rule property were added.
5. **Hostile input** ([tests/test_hostile.py](tests/test_hostile.py), [tests/test_cli.py](tests/test_cli.py)): a 1 MB
   expression (rejected in under 50 ms), the longest legal expression, Arabic-Indic and fullwidth digits, NUL, zero
   width spaces, combining accents, numbers with 30 digits, path-like zone names, the first and last minutes of years
   1 and 9999 in UTC+14 and UTC-11, naive datetimes, `-n 0`, `--from 2027-02-30`, and a closed pipe.

## Edge cases covered (rule id, where the test is)

| Case | Rule | Test |
| --- | --- | --- |
| Run time inside a DST gap runs once, right after the gap (or never with `--gap skip`) | T2 | `test_dst.py` |
| Run time inside a DST overlap runs on the first pass (or both, in real-time order, with `--overlap all`) | T3 | `test_dst.py` |
| A shifted gap run and a real run at the same instant run once | T4 | `test_dst.py` (Apia, `*/15 2,3`) |
| 30-minute DST (Lord Howe), negative DST (Dublin), midnight that does not exist (Santiago), a skipped calendar day (Apia, 30 Dec 2011) | T5 | `test_dst.py` |
| Day-of-month OR day-of-week; `*` and `*/n` switch to AND (Vixie rule) | D1-D3 | `test_days.py` |
| `L`, `5L` (last Friday), `1#2` (second Monday), no fifth Monday | D4, D5 | `test_days.py` |
| Leap years (2000 yes, 2100 no), Feb 29 runs 8 years apart around 2100 | D6 | `test_days.py` |
| Schedules that can never run (`0 0 30 2 *`) return `None` without searching | N4 | `test_days.py` |
| Rare schedules found by jumping months and days | N6 | `test_hostile.py` |
| Reversed ranges, step 0, out-of-range and huge numbers, empty items, extra `/` or `-` | P5, P6 | `test_parse.py` |
| Seconds or year fields (6 or 7 fields) rejected with a hint | P4 | `test_parse.py` |
| Names in any case, `MONDAY` gets a hint, `MON-SUN` is the whole week, `7` is Sunday | P6, P8 | `test_parse.py` |
| Macros, `@reboot` rejected | P9 | `test_parse.py` |
| Naive `--from` inside a gap or overlap: refused with both readings | C2 | `test_cli.py` |
| Years 1 and 9999, zones at UTC+14 and UTC-11 | N4 | `test_hostile.py` |

## Not handled (on purpose)

- Seconds and year fields (Quartz, AWS EventBridge), `W` (nearest weekday), `L-3`, `@reboot`: rejected with an error.
- Wrapping ranges such as `FRI-MON`: rejected (P6), because crons disagree on them. Write `FRI-SUN,MON`.
- cronie applies its DST handling only to jobs that run at a specific time or less often than hourly, and treats a
  change of more than 3 hours as a clock correction. cronproof applies one policy to every job and every change
  (including Apia's skipped day), so a result never depends on how the fields were written; use `--overlap all`
  for real-time behaviour in the repeated hour.
- The oracle covers 1973 onwards (zone offsets before that can have seconds, and the oracle walks whole minutes).
  The engine itself is exact for any year; hand-written tests cover years 1 and 9999.
- `check` finds DST changes by probing every hour, so a zone offset that lasted less than an hour would be missed.
  `next` and `prev` do not use that probe.

## Main decisions

- **Defaults follow cron(8).** The cronie manual page says: *"If time was adjusted one hour forward, those jobs
  that would have run in the interval that has been skipped will be run immediately. Conversely, if time was
  adjusted backward, running the same job twice is avoided."* That is `gap="shift"` and `overlap="first"`. Both are
  switchable, and the other two policies are tested just as hard.
- **Strict parsing, helpful errors.** Anything a cron implementation might read two ways is rejected with a hint
  rather than guessed (reversed ranges, `MONDAY`, six fields). Every error carries a column.
- **Search on the wall clock, order in real time.** The engine finds matching wall-clock minutes by jumping over
  whole months, days and hours, then maps each to real instants. A min-heap with a proven bound puts the instants in
  real-time order, which only matters inside an overlap. The argument is in the comment above
  `iter_after` in [src/cronproof/_search.py](src/cronproof/_search.py).
- **Exact "never".** Whether a schedule can ever run depends only on (month, month length, weekday of the 1st), and
  every combination occurs in the 400-year Gregorian cycle, so `can_fire` is exact and instant.
- **No dependencies.** The package uses only the standard library (`zoneinfo`; `tzdata` from PyPI on Windows only).
  pytest and Hypothesis are test-only.

## How AI tools were used

An AI coding assistant was used as a pair programmer during the build: drafting parts of the implementation
and the tests from the spec, and reviewing the code. The spec, the choice of rules and defaults, the hand-worked
expected values and the decision to test against an oracle and with planted bugs are ours, and every line was read
and run before it was committed. The planted-bug tool exists partly for that reason: it checks the tests instead of
trusting them.

## Layout

```
SPEC.md                    the rules, written first
src/cronproof/_parse.py    P rules: scanner, errors with columns, canonical form
src/cronproof/_days.py     D rules and the exact never-fires check
src/cronproof/_zone.py     T rules: wall time -> instants (normal, gap, overlap)
src/cronproof/_search.py   N rules: month/day/hour jumping and real-time ordering
src/cronproof/_explain.py  English
src/cronproof/_check.py    the check command's warnings
src/cronproof/cli.py       C rules
tests/                     table tests per rule, oracle, properties, hostile input, CLI
tools/plant_bugs.py        planted-bug check of the test suite
```

MIT licence.
