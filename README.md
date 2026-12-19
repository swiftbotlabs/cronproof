# cronproof

**APScheduler 3.11.3 never runs a midnight monthly job on 1 April.** A job at midnight on the 1st (`0 0 1 * *`, what
cron calls `@monthly`) in London runs on 1 March 2027, and APScheduler schedules its next run for 1 May. cronproof
answers 1 April, and checks its answer with a second, independent implementation:

```console
$ python tools/apscheduler_april.py --vendor DIR      # before: APScheduler 3.11.3
APScheduler 3.11.3, "0 0 1 * *" in Europe/London, 2027: Jan 1, Feb 1, Mar 1, May 1, Jun 1, Jul 1, Aug 1, Sep 1, Oct 1, Nov 1, Dec 1
missing: 2027-04-01 (after the run at 2027-03-01T00:00:00+00:00, the next run it schedules is 2027-05-01T00:00:00+01:00)
$ cronproof next "0 0 1 * *" --tz Europe/London --from 2027-03-01T00:00Z -n 1 --certify      # after
2027-04-01T00:00:00+01:00
certified: 1 run; every matching minute of 33 days checked independently
```

That midnight happens exactly once (London's clocks changed at 01:00 on 28 March). It happens in every year we
tried (2024-2029), in Berlin and New York too, and to a job at 00:30 (jobs at 01:00, 09:00 and 23:00 on the 1st keep
their April run). A real `BackgroundScheduler` on a fake clock does the same
(`--live`; `DIR` is a folder holding APScheduler 3.11.3). With no third-party code at all, the checker refuses
APScheduler's answer: `python -m cronproof.certify docs/differential/apscheduler-april.json` prints
`REFUSED: missing run 2027-04-01T00:00:00+01:00`.

**Cron schedules that stay right when the clocks change, with answers you do not have to trust.** A cron expression
parser and scheduler for Python and the command line: parse, explain, next and previous run times in any IANA time
zone, a `check` command that tells you on which real dates DST will move or merge your job, and an independent
checker that certifies every answer it gives. Its behaviour is written down first in [SPEC.md](SPEC.md).

**Discipline: Precision.** Code Olympics Winter Championship 2026.
**Demo video:** [youtu.be/9eOTKC0c0Ds](https://youtu.be/9eOTKC0c0Ds) (2 min 33 s, narrated; the same file is in [docs/demo.mp4](docs/demo.mp4)). Every terminal frame in it replays a real
session recorded on 19 December from a clean clone of commit 8a42b48, the commit before the one that adds the video:
APScheduler losing 1 April, `python3 test.py` passing all 770 tests, the claims check, three hostile inputs, and
`--certify` refusing a planted bug. Long waits are cut, and each cut is labelled on screen.

| | |
| --- | --- |
| Tests | **770**, one command on Linux, macOS and Windows: `python test.py` |
| CI | [.github/workflows/ci.yml](.github/workflows/ci.yml): Ubuntu, macOS, Windows x Python 3.11 and 3.14, and the claims check |
| Mutation testing | **3304 of 3331** mutants killed; the other 27 are equivalent, each listed with its reason ([docs/mutation.md](docs/mutation.md)); `python tools/mutation.py` reproduces it and fails on any unexplained survivor |
| Planted bugs | 25 of 25 caught ([docs/plant_bugs.txt](docs/plant_bugs.txt)) |
| Independent checker | every `next`/`prev` answer can be certified by a second implementation that shares no code with the engine (`--certify`) |
| Against other libraries | 168 DST cases + 24 hostile cases vs croniter 8.0.0 and APScheduler 3.11.3, and the real cronie 1.7.2 daemon on a fake clock ([docs/hostile.md](docs/hostile.md)) |
| Edge cases | all 91 edge cases, each with its SPEC rule, the tests that cover it (pytest node ids) and handled or not, with the reason: [docs/edge-cases.md](docs/edge-cases.md), generated from the suite |
| How it works | [docs/walkthrough.md](docs/walkthrough.md): the search and the independent checker on one page |
| Claims check | `python tools/check_claims.py` recomputes every number in this README (tests collected, mutation report, planted bugs, commits, edge cases, cases run); CI fails if one differs |

## Run the tests (one command)

```sh
git clone https://github.com/swiftbotlabs/cronproof && cd cronproof
python test.py
```

`test.py` (standard library only) makes a virtualenv in `.venv`, installs the package with its test extras (pytest,
Hypothesis) and runs the whole suite: 770 tests in about 55 seconds. It works the same on Linux, macOS and
Windows (use `py test.py` or `python3 test.py` if that is what your Python is called). Needs Python 3.11 or newer.
Extra arguments go to pytest: `python test.py -k dst -v`. `./test.sh` does the same.

- `CRONPROOF_DEEP=1 python test.py`: 10 times the property-test examples, with fresh random seeds.
- `CRONPROOF_TIME_SCALE=3 python test.py`: stretches the speed limits in the hostile-input tests for slow machines
  (CI uses 3).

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

## Answers you can check: `--certify`

A scheduler that is wrong twice a year looks right the rest of the time, so cronproof does not ask to be trusted.
[src/cronproof/certify.py](src/cronproof/certify.py) is a second, independent implementation of the spec's rules
(SPEC V1-V5): its own parser, its own day rules, and its own reading of DST (it asks `zoneinfo` for both readings of
every matching wall-clock minute, and bisects to the second for the end of a gap). It imports nothing from the engine
(a test checks that), and it does not search: it takes an answer and checks every matching minute of every day the
answer covers, plus the days around it.

```console
$ cronproof next "0 0 1 * *" --tz Europe/London --from 2027-03-01T00:00Z -n 2 --certify
2027-04-01T00:00:00+01:00
2027-05-01T00:00:00+01:00
certified: 2 runs; every matching minute of 63 days checked independently

$ cronproof next "0 0 1 * *" --tz Europe/London --from 2027-03-01T00:00Z -n 2 --json --certify > answer.json
$ python -m cronproof.certify answer.json
CERTIFIED: 2 runs; every matching minute of 63 days (2027-02-28 to 2027-05-01) checked
```

It checks answers from anywhere. Give it what APScheduler 3.11.3 answers for the same question (1 May and 1 June,
kept in [docs/differential/apscheduler-april.json](docs/differential/apscheduler-april.json)):

```console
$ python -m cronproof.certify docs/differential/apscheduler-april.json
REFUSED: missing run 2027-04-01T00:00:00+01:00: the schedule runs then, and it lies inside the answer's span
```

How the search and the checker work, function by function, with the invariants and where each is tested:
[docs/walkthrough.md](docs/walkthrough.md).

Exit codes: 0 certified, 1 refused (with the first wrong, missing or out-of-order run), 2 unreadable file. A short
answer is accepted only if the schedule really has no further run in years 1-9999, and "never runs" is confirmed
by the checker's own test of every day of 2000-2027 (28 years hold every month shape).

## What other cron libraries answer

The same questions, asked of croniter 8.0.0 and APScheduler 3.11.3 (run in a sandbox with no network, because they are
third-party code), with cronproof's answers certified by the checker above.

- **APScheduler 3.11.3 leaves runs out around DST changes.** In 168 cases (12 schedules x 9 zones, starting 6 hours
  before every DST change of 2027 and Samoa's skipped day in 2011) it leaves out a run in 16 and places a run late
  in 6. croniter and cronproof get all 168 right ([docs/differential/README.md](docs/differential/README.md)).
  In a running scheduler it is worse: after the 1 March run it schedules 1 May (the top of this page). The first
  case of the table, by hand:

  ```python
  >>> from datetime import datetime, timezone
  >>> from apscheduler.triggers.cron import CronTrigger
  >>> CronTrigger.from_crontab('0 0 1 * *', timezone='Europe/London').get_next_fire_time(
  ...     None, datetime(2027, 3, 27, 19, tzinfo=timezone.utc))
  datetime.datetime(2027, 5, 1, 0, 0, tzinfo=zoneinfo.ZoneInfo(key='Europe/London'))   # 1 April is missing
  ```

- **APScheduler 3.11.3 silently drops `#k` after a weekday name**: `0 0 * * FRI#2` (second Friday) runs every
  Friday, and `MON#9` is accepted; `5#2` is rejected. cronproof reads `FRI#2` correctly and rejects `MON#9` with
  "week number 9 is out of range 1-5 (column 13)".

  ```python
  >>> CronTrigger.from_crontab('0 0 * * FRI#2', timezone='UTC')
  <CronTrigger (month='*', day='*', day_of_week='fri', hour='0', minute='0', timezone='UTC')>
  ```

- **croniter 8.0.0 uses the OR rule for `0 0 */2 * MON`** (first run: Sunday 3 January 2027). cron treats a day field
  that starts with `*` as unrestricted for that rule, so the job runs only on odd-dated Mondays.
- **The real cron daemon agrees with cronproof, and disagrees with its own `cronnext` tool.**
  [tools/cronie/run.py](tools/cronie/run.py) runs Ubuntu's cronie 1.7.2 `crond` inside bwrap on a libfaketime
  clock and records which jobs it starts around six midnights. On the 30 day-rule questions, cronproof and crond
  agree on all 30; `cronnext`, shipped in the same package, disagrees with crond on 5 (it says `0 0 * * */2` runs
  every day; crond runs it on Sunday, Tuesday, Thursday and Saturday): [docs/differential/cronie-days.md](docs/differential/cronie-days.md).

To reproduce: put croniter 8.0.0 and APScheduler 3.11.3 in a folder (`pip install --target DIR croniter==8.0.0
APScheduler==3.11.3`), then, in a sandbox with no network (we used bubblewrap),
`python tools/compare_libs.py run --vendor DIR run.json`, `python tools/hostile_table.py others others.json
--vendor DIR` and `python tools/apscheduler_april.py --vendor DIR --json OUT` (the 1 April skip; `--zone` and
`--year` ask about other places and years). The reports are then made without third-party code: `python tools/compare_libs.py report run.json
OUT.md`, `python tools/hostile_table.py measure ours.json` and `python tools/hostile_table.py report ours.json
others.json OUT.md`. The cronie runs need Linux with bwrap and apt: `python tools/cronie/run.py setup WORK`, then
`python tools/cronie/run.py days WORK OUT.md`.

All 24 hostile cases (leap days across 2100, February 30, the 5th Monday of February, steps larger than the field,
the first and last minutes of the calendar, Samoa's lost day), with times and every difference explained:
[docs/hostile.md](docs/hostile.md). cronproof answers each of them in well under a millisecond, and decides that
`0 0 30 2 *` never runs in 0.07 ms (APScheduler searches for about 118 ms).

## Command line

```
cronproof next    EXPR [--tz ZONE] [--from TIME] [-n N] [--gap shift|skip] [--overlap first|all] [--json] [--certify]
cronproof prev    EXPR  (same options)
cronproof explain EXPR
cronproof check   EXPR [--tz ZONE] [--from TIME] [--gap ...] [--overlap ...] [--json]
python -m cronproof.certify ANSWER.json|-
```

- `--from` is ISO 8601 (`2027-03-14T02:30`, `2027-03-14T02:30:00+01:00`, `...Z`) or `now` (default). A time
  without an offset is read in `--tz`. If that wall time does not exist, or exists twice, the command stops and names
  the two possible offsets instead of guessing.
- `-n` is 1 to 1000. Exit codes: 0 success, 1 `check` found a schedule that can never run, 2 bad input, 3 an answer
  the checker refused. Errors are one line on stderr with a caret under the bad column. No input prints a Python
  traceback (tested).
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

from cronproof.certify import certify, Refused
certify("30 2 * * *", "America/New_York", "shift", "first", start, runs, "next", n=10)  # Certificate, or Refused
```

Times you pass in must be timezone-aware (a naive datetime raises `ValueError`: it has no single instant). Results
are aware datetimes in the schedule's zone, with `fold=1` on the second pass of an overlap. One Python pitfall: two
aware datetimes in the same `ZoneInfo` are compared and subtracted by wall time, ignoring `fold`. Convert to UTC
before comparing results across a DST change (`tests/test_dst.py::test_n3_fold_is_set_on_second_pass` shows it).

## How it is tested

1. **The spec came first.** [SPEC.md](SPEC.md) was the first commit. Every rule has an id (`P3`, `D1`, `T2`, `N4`,
   `C2`, `V3`...), and the tests name the rules they check, so `grep -rn "T2" tests/` lists the evidence for a rule.
   Expected values in the table tests were worked out by hand from calendars and the zones' published rules, not
   copied from the program's output. Every error message, with its column, and every sentence of `explain` and
   `check` is pinned.
2. **A brute-force oracle** ([tests/oracle.py](tests/oracle.py)) re-implements the day rules and the DST rules in the
   most direct way possible: walk real time one UTC minute at a time, read the wall clock, and apply the spec's
   sentences. It shares no search or DST code with the engine.
3. **Property tests** ([tests/test_properties.py](tests/test_properties.py), Hypothesis) generate random valid
   expressions from the grammar, random zones (all 400+ IANA zones, weighted towards 17 zones with unusual DST), and
   start times that are mostly within 36 hours of a real DST change between 1975 and 2095. For each case the engine's
   `next` and `prev` sequences over a 60-hour window must equal the oracle's exactly, under all four gap/overlap
   policies. Two more property tests draw cases the same way and require the independent checker to certify the
   engine's answers and the oracle's ([tests/test_certify.py](tests/test_certify.py)). Other properties: `next(t) > t`, `prev(next(t)) <= t`,
   no run is skipped before `next(t)`, the day rules match the oracle for all 12 months of random years in 1..9999,
   the canonical form re-parses to the same schedule, and any text at all either parses or raises `CronError`.
4. **Mutation testing** ([docs/mutation.md](docs/mutation.md)). mutmut 3.10 made 3331 small changes to the package,
   one at a time (`<` to `<=`, a number plus one, a string changed, an argument dropped...), and ran the tests against
   each. 3304 were caught (38 of them because the tests stopped finishing: a loop that never ends, or a scan of the
   whole calendar). The other 27 cannot be caught by any input (for example `>` changed to `>=` when comparing with a
   wall time inside a DST gap, which no instant ever reads), and each is listed with that reason. Working through the
   survivors found real bugs, now fixed: `explain` said "every every day of the week", "every the last Friday" and
   "June 31", and a gap that ends on a second (Liberia, 1972) was read to the minute. It also found code no test
   reached, now tested: runs held back by a DST overlap in the first and last hour of the calendar, and a schedule
   that can only run in a 28-day February.
5. **Planted bugs.** `python tools/plant_bugs.py` plants 25 realistic bugs one at a time (overlap on the wrong pass,
   the gap read with the wrong offset, the `*/2` day rule, `L` always the 31st, leap years forgotten, `>=` instead of
   `>`, wall-clock instead of real-time ordering...) and checks that the suite fails for each: 25 of 25 caught.
6. **Hostile input** ([tests/test_hostile.py](tests/test_hostile.py), [tests/test_fuzz.py](tests/test_fuzz.py)): random
   bytes, any Unicode text and near-miss edits of valid expressions, each with a time limit; a 1 MB expression, the
   longest legal expression, Arabic-Indic and fullwidth digits, NUL, zero-width spaces, 32-digit numbers, the
   first and last minutes of years 1 and 9999 in UTC+14 and UTC-12, naive datetimes, `-n 0`, `--from 2027-02-30`
   and a closed pipe. Measured times are in [docs/hostile.md](docs/hostile.md).
7. **Other implementations**: the differential runs above, and CI on three operating systems.

## Edge cases covered (rule id, where the test is)

All 91 edge cases, each with the exact tests that cover it (pytest node ids), and the ones not handled with the
reason, are in [docs/edge-cases.md](docs/edge-cases.md). `tools/edge_cases.py` generates that table from SPEC.md and
the collected tests, and CI fails if a test it names is renamed or removed. The main ones:

| Case | Rule | Test |
| --- | --- | --- |
| Run time inside a DST gap runs once, right after the gap (or never with `--gap skip`) | T2 | `test_dst.py` |
| Run time inside a DST overlap runs on the first pass (or both, in real-time order, with `--overlap all`) | T3 | `test_dst.py` |
| A shifted gap run and a real run at the same instant run once | T4 | `test_dst.py` (Apia, `*/15 2,3`) |
| 30-minute DST (Lord Howe), negative DST (Dublin), midnight that does not exist (Santiago), a skipped calendar day (Apia, 30 Dec 2011), a gap that ends on a second (Monrovia, 1972) | T5 | `test_dst.py`, `test_certify.py` |
| Day-of-month OR day-of-week; `*` and `*/n` switch to AND (as the cron daemon does) | D1-D3 | `test_days.py` |
| `L`, `5L` (last Friday), `1#2` (second Monday), no fifth Monday | D4, D5 | `test_days.py` |
| Leap years (2000 yes, 2100 no), Feb 29 runs 8 years apart around 2100 | D6 | `test_days.py` |
| Schedules that can never run (`0 0 30 2 *`) return `None` without searching | N4 | `test_days.py` |
| A schedule that needs a 28-day February: `0 0 */21 2 5L` (the 22nd as the last Friday; next in 2030, 2041, 2047) | N4, D5 | `test_feb_shapes.py` |
| Rare schedules found by jumping months and days | N6 | `test_hostile.py` |
| Reversed ranges, step 0, out-of-range and huge numbers, empty items, extra `/` or `-` | P5, P6 | `test_parse.py` |
| Seconds or year fields (6 or 7 fields) rejected with a hint | P4 | `test_parse.py` |
| Names in any case, `MONDAY` gets a hint, `MON-SUN` is the whole week, `7` is Sunday | P6, P8 | `test_parse.py` |
| Macros, `@reboot` rejected | P9 | `test_parse.py` |
| Naive `--from` inside a gap or overlap: refused with both readings | C2 | `test_cli.py` |
| Years 1 and 9999, zones at UTC+14 and UTC-12; a DST overlap in the first and the last hour of the calendar (a rule-only zone) | N4, T3, V3 | `test_hostile.py`, `test_certify.py`, `test_mutation_followup.py` |
| A wrong, missing, repeated or out-of-order run in an answer is refused, naming it | V1-V5 | `test_certify.py` |

## Not handled (on purpose)

- Seconds and year fields (Quartz, AWS EventBridge), `W` (nearest weekday), `L-3`, `@reboot`: rejected with an error.
- Wrapping ranges such as `FRI-MON`: rejected (P6), because crons disagree on them. Write `FRI-SUN,MON`.
- cronie applies its DST handling only to jobs that run at a specific time or less often than hourly, and treats a
  change of more than 3 hours as a clock correction. cronproof applies one policy to every job and every change
  (including Apia's skipped day), so a result never depends on how the fields were written; use `--overlap all`
  for real-time behaviour in the repeated hour.
- The oracle covers 1973 onwards (zone offsets before that can have seconds, and the oracle walks whole minutes).
  The engine and the checker are exact for any year; hand-written tests cover years 1 and 9999 and Liberia's 1972
  change.
- `check` finds DST changes by probing every hour, so a zone offset that lasted less than an hour would be missed.
  `next`, `prev` and the checker do not use that probe.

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
- **A checker that is not the engine.** The checker is written differently on purpose (no search, no shared
  helpers, standard library only), so one mistake cannot sit in both.
- **No dependencies.** The package uses only the standard library (`zoneinfo`; `tzdata` from PyPI on Windows only).
  pytest and Hypothesis are test-only.

## How AI tools were used

An AI coding assistant was used throughout the build: drafting most of the implementation and the tests from the
spec, running the mutation, differential and planted-bug tools, and reviewing the code. The spec, the choice of rules
and defaults, the hand-worked expected values and the decision to check answers with a second implementation are ours,
and every line was read and run before it was committed. The checker, the mutation gate and the planted bugs exist
partly for that reason: they check the code and the tests instead of trusting them.

## When it was written

Every commit is after the start of the event (18 December 2026, 18:00 UTC): the first, the spec, is at 18:13 UTC,
and `git log --format='%aI %s'` lists the rest (40 commits). Some commits show the builder's local time
(+05:30); 23:43 +05:30 is 18:13 UTC.

## Layout

```
SPEC.md                       the rules, written first (P parsing, D days, T time zones, N search, C CLI, V checker)
src/cronproof/_parse.py       P rules: scanner, errors with columns, canonical form
src/cronproof/_days.py        D rules and the exact never-fires check
src/cronproof/_zone.py        T rules: wall time -> instants (normal, gap, overlap)
src/cronproof/_search.py      N rules: month/day/hour jumping and real-time ordering
src/cronproof/_explain.py     English
src/cronproof/_check.py       the check command's warnings
src/cronproof/cli.py          C rules
src/cronproof/certify.py      V rules: the independent checker
tests/                        table tests per rule, oracle, properties, hostile input, CLI, checker
test.py                       the one command
.github/workflows/ci.yml      CI on Ubuntu, macOS and Windows
docs/edge-cases.md            every edge case: its rule, its tests, handled or not (generated)
docs/walkthrough.md           the search and the checker, one page
tools/check_claims.py         recomputes every number in this README; run in CI
tools/edge_cases.py           generates docs/edge-cases.md from SPEC.md and the collected tests
tools/apscheduler_april.py    the 1 April skip, re-runnable (third-party code: run it in a sandbox)
tools/mutation.py             mutation score and its gate (docs/mutation.md)
tools/plant_bugs.py           planted-bug check of the test suite
tools/hostile_table.py        hostile cases, timed, vs croniter and APScheduler (docs/hostile.md)
tools/compare_libs.py         168 DST cases vs croniter and APScheduler (docs/differential/)
tools/cronie/run.py           the real cronie daemon on a fake clock (docs/differential/cronie-days.md)
```

MIT licence.
