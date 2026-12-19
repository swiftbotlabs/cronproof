# cronproof specification

This file was written before the code. Every rule has an id (`P3`, `D2`, ...). Tests name the rule they check, so
`grep -rn "D2" tests/` shows the evidence for a rule. Where cron implementations disagree, the rule says which one
we follow and why.

## P: parsing an expression

- **P1. Input type.** The library accepts `str` only. Anything else raises `TypeError`. Every other bad input raises
  `CronError` (a `ValueError`) with a message and a 0-based column. No input makes the parser raise anything else.
- **P2. Size.** An expression longer than 1024 characters is rejected before any other work.
- **P3. Characters.** Allowed: ASCII letters, ASCII digits, space, tab and `* , - / @ # ?`. Anything else is rejected
  with its column, including non-ASCII digits (`٣`, `３`), NUL, newlines inside the expression and other control
  characters. Spaces, tabs, `\r` and `\n` at either end are ignored.
- **P4. Fields.** Fields are separated by runs of spaces or tabs. An expression has exactly 5 fields:
  `minute hour day-of-month month day-of-week`, or is a single macro (P9). 6 or 7 fields are rejected with a hint
  that seconds and year fields are not supported. An empty or blank expression is rejected.
- **P5. Field grammar.**
  ```
  field  := item ("," item)*
  item   := base ["/" step]          | special (P8)
  base   := "*" | "?" | value | value "-" value
  value  := digits | name
  step   := digits                    (1 or more)
  ```
  Empty items (`1,,2`, `1,`, `,1`) are rejected. Leading zeros are allowed (`07`). Numbers of any length are read
  exactly and checked against the field range, so `99999999999999999999` is an out-of-range error, not an overflow.
- **P6. Ranges.** minute 0-59, hour 0-23, day-of-month 1-31, month 1-12, day-of-week 0-7 where 0 and 7 are both
  Sunday. A range `a-b` needs `a <= b`; a reversed range (`5-1`, `FRI-MON`) is rejected with a hint, because some
  crons wrap it and some reject it, and a schedule should not depend on which cron reads it. Step 0 is rejected.
  A step larger than the span is allowed (`*/90` in minutes is just minute 0).
- **P7. `value/step`.** `a/n` means `a-max/n` (as in cronie and most libraries). `*/n` means `min-max/n`.
- **P8. Names and specials.** Month names `JAN`..`DEC` and day names `SUN`..`SAT`, any case, three letters only
  (`MONDAY` is rejected with a hint). Names may be range ends; as the end of a range that starts on another day, `SUN` means 7, so `MON-SUN` is the
  whole week (and `SUN-SUN` is Sunday). A name cannot be a step. `?` means the same as `*` and
  is allowed only in the two day fields. Day-of-month also accepts `L` (last day of the month). Day-of-week also
  accepts `dL` (last weekday `d` of the month, e.g. `5L` last Friday) and `d#k` (k-th weekday `d`, k = 1..5, e.g.
  `1#1` first Monday). Specials cannot take a step or be range ends.
- **P9. Macros.** `@yearly`, `@annually` = `0 0 1 1 *`; `@monthly` = `0 0 1 * *`; `@weekly` = `0 0 * * 0`;
  `@daily`, `@midnight` = `0 0 * * *`; `@hourly` = `0 * * * *`. Any case. `@reboot` is rejected (it has no time).
  A macro followed by anything else is rejected.
- **P10. Canonical form.** Every schedule prints as a canonical 5-field expression (sorted, merged ranges, names
  turned into numbers, Sunday as 0). Parsing the canonical form gives the same schedule (same matches, same day rule).

## D: which days match

- **D1. Star fields.** A day field is *unrestricted* when its text starts with `*` or `?`. This is the Vixie/cronie
  rule (cronie's `src/entry.c` sets `DOM_STAR` when the field's first character is `*`), so `*/2` counts as
  unrestricted even though it does not match every day.
- **D2. OR rule.** If both day fields are restricted, a day matches when day-of-month matches OR day-of-week matches.
- **D3. AND rule.** If either day field is unrestricted, a day matches when both fields match it.
- **D4. `L`.** Day-of-month `L` matches the last day of each month (Feb 28 or 29 by the Gregorian leap rule).
- **D5. `dL` and `d#k`.** `dL` matches the last weekday `d` of the month; `d#k` the k-th one. A month without a 5th
  Monday has no `1#5` day. These count as day-of-week items for D1-D3.
- **D6. Calendar.** Proleptic Gregorian, years 1..9999. Leap years: divisible by 4, except centuries not divisible
  by 400 (2100 is not a leap year, 2000 is).

## T: from wall-clock minutes to real instants

A schedule names wall-clock minutes in one IANA time zone (default UTC). A fire time is a real instant.

- **T1. Normal minute.** A matching wall-clock minute that happens exactly once fires once, at that instant.
- **T2. Gap (clocks go forward).** A wall-clock minute that does not exist on that day (for example 02:30 in
  New York on the second Sunday of March, or 01:30 in London on the last Sunday of March) cannot fire as written.
  - `gap="shift"` (default): if any matching minute falls in a gap, the schedule fires once at the first instant
    after the gap (03:00 in New York, 02:00 in London). This matches cronie's cron(8): jobs "that would have run
    in the interval that has been skipped will be run immediately". The job that runs "every night at 02:30" still
    runs that night.
  - `gap="skip"`: matching minutes inside a gap do not fire.
- **T3. Overlap (clocks go back).** A wall-clock minute that happens twice (01:30 in New York on the first Sunday
  of November, or in London on the last Sunday of October).
  - `overlap="first"` (default): fire once, at the first occurrence.
  - `overlap="all"`: fire at both occurrences.
- **T4. Order.** Fire times are strictly increasing. Two rules that give the same instant (a shifted gap minute and
  the matching minute right after the gap) fire once.
- **T5. Any zone.** T1-T4 hold for every IANA zone, including 30-minute DST (Australia/Lord_Howe), negative DST
  (Europe/Dublin), transitions at midnight (America/Santiago, where 00:00 does not exist on the spring day) and a
  skipped calendar day (Pacific/Apia, 30 December 2011).

## N: next and previous

- **N1.** `next(t)` is the first fire instant strictly after `t`; `prev(t)` is the last fire instant strictly before
  `t`. Seconds and microseconds of `t` count (`next(10:00:30)` for `* * * * *` is 10:01).
- **N2.** `t` must be timezone-aware. A naive datetime raises `ValueError`, because guessing its zone is a bug.
- **N3.** The result is an aware datetime in the schedule's zone, with the right `fold` for overlap instants.
- **N4. Never.** A schedule that can never fire (`0 0 30 2 *`, `0 0 31 4,6,9,11 *`) returns `None` at once, without
  searching. A schedule with no fire before year 10000 (or after year 1 for `prev`) returns `None`.
- **N5. Properties.** For every aware `t`: `next(t) > t`; `prev(t) < t`; no fire lies strictly between `t` and
  `next(t)`; `prev(next(t)) <= t`; `next(prev(t)) >= t`.
- **N6. Rare schedules.** Schedules that fire once in years (`0 0 29 2 *` fires on leap days, 8 years apart
  around 2100; `0 0 29 2 1` is the OR rule, so it also fires every Monday in February) are found quickly, by
  jumping whole months and days, not minutes.

## C: command line

- **C1.** `cronproof next|prev EXPR [--tz ZONE] [--from TIME] [-n N] [--gap shift|skip] [--overlap first|all] [--json]`,
  `cronproof explain EXPR`, `cronproof check EXPR [--tz ZONE]`.
- **C2.** `--from` defaults to now. An ISO time with an offset is used as is. A time without an offset is read in
  `--tz`; if that wall time is in a gap or an overlap, the command stops with an error naming both readings instead
  of picking one.
- **C3.** `-n` is 1..1000.
- **C4.** Exit codes: 0 success, 1 `check` found a problem (never fires, or an error-level warning), 2 bad input.
  Errors go to stderr as one line plus a caret under the bad column. No input prints a Python traceback.
- **C5.** `check` lists warnings: OR rule in effect (D2), a starred-step day field that silently switches to the AND
  rule (D1), a schedule that never fires or fires less than once a year, and the real dates in the next 2 years when
  a DST gap or overlap changes when the job runs in `--tz`.

## V: an answer anyone can check (added 19 December)

A list of run times printed by `next` or `prev` can be checked by `cronproof.certify`, which shares no code with the
engine (no import from the package, its own reader for expressions, no next-run search).

- **V1. Exact.** An answer is certified only if every time in it is a run of the schedule under the stated gap and
  overlap policies, and no run of the schedule lies between the start and the last time of the answer.
- **V2. Order.** The times must be strictly after the start (before it, for `prev`), strictly increasing in real time
  (decreasing for `prev`) and never repeated.
- **V3. Count.** With `n` given, the answer must have exactly `n` times, or fewer only when the schedule has no
  other run in years 1-9999 beyond the last time given (a schedule that never runs, or the last runs before the
  calendar ends, N4). A short answer is refused with a run it left out.
- **V4. Day by day.** The checker reads every calendar day in the answer's span (and the day before it), decides
  whether the day matches by D1-D6, and turns each matching wall-clock minute into instants with `zoneinfo` directly:
  no jumps, no heap, no bounds that could hide an engine bug. For a minute inside a gap, it finds where the gap ends
  by bisection to the second, since offsets, and so gap ends, are whole seconds (Liberia's 1972 change ended at
  00:44:30).
- **V5. Refusals say why.** A refused answer names the first missing, extra, misordered or out-of-range time.
  `python -m cronproof.certify FILE` exits 0 when certified, 1 when refused, 2 when the file cannot be read.
  `cronproof next|prev ... --certify` runs the check on its own answer and exits 3 if it is ever refused.

## Out of scope (rejected with a clear error, or not handled)

- Seconds and year fields (Quartz, AWS), `W` (nearest weekday), `L-n` offsets, `@reboot`.
- Wrapping ranges (`FRI-MON`): rejected by P6.
- Times before 1970 in zones whose historical offsets had seconds (for example Amsterdam before 1937): fire times
  are still exact instants, but the oracle walks whole minutes, so the oracle tests only cover 1973 onwards.
