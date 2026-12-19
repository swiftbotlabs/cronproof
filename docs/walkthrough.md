# Walkthrough: the search and the checker

Two files answer "when does this schedule run?" in two unrelated ways. [`_search.py`](../src/cronproof/_search.py)
(the engine, 210 lines) finds runs quickly by jumping. [`certify.py`](../src/cronproof/certify.py) (the checker,
351 lines) checks a finished answer slowly and plainly, one calendar day at a time. Each is short enough to explain
at a whiteboard; the links below go to the exact lines.

## `_search.py`: find wall-clock minutes, then put instants in real-time order

A schedule names wall-clock minutes (what the clock on the wall shows). DST changes only which real instants a wall
minute stands for: none (a gap), one, or two (an overlap). So the engine works in two steps.

**Step 1, find the next matching wall minute.** [`next_wall`](../src/cronproof/_search.py#L54) works like an
odometer from the largest unit down: month, day, hour, minute. At each level
[`_first_at_or_after`](../src/cronproof/_search.py#L44) bisects the sorted values that match (kept by
[`_Sorted`](../src/cronproof/_search.py#L24), whose `days(year, month)` asks
[`days_in_shape`](../src/cronproof/_days.py#L19) for the matching days of that month: the D rules). If the current
value matches, go down a level; if a later one does, jump to it and reset the smaller units; if none does, carry
into the next larger unit. A carry can make an impossible value (month 13, day 32, hour 24); the level above finds
nothing for it and carries again, so no impossible date is ever built. Every pass through the loop either returns or
moves at least one unit forward, which is why `0 0 29 2 *` costs a few steps per year, not a scan of minutes (N6).
[`prev_wall`](../src/cronproof/_search.py#L87) is the mirror image, with
[`LAST`](../src/cronproof/_search.py#L84) = (12, 31, 23, 59) as the values to reset to.

**Step 2, turn each wall minute into instants and order them.**
[`_classified`](../src/cronproof/_search.py#L117) calls [`classify`](../src/cronproof/_zone.py#L59), which compares the
zone's two readings of the wall time (fold 0 and fold 1): equal offsets mean a normal minute (one instant); two
instants that both read back as that wall time mean an overlap; otherwise it is a gap, and
[`_first_true`](../src/cronproof/_zone.py#L47) bisects to the first whole second after it. `_classified` returns
two things: all the instants (for ordering) and the ones the policy fires at (gap shift: the gap's end, skip: none;
overlap first: the earlier, all: both).

[`iter_after`](../src/cronproof/_search.py#L144) runs the two steps in a loop. It starts 24 hours before `after`
([`SLACK`](../src/cronproof/_search.py#L19)), because a zone offset is under 24 hours, so a wall minute up to a day
"earlier" can still have an instant after `after` (the second pass of an overlap); a fixed-offset zone starts at
the exact wall reading instead. Fire instants after `after` go
into a min-heap. Then comes the one idea worth remembering, written above the function: for each wall time `w` let
`L(w)` be its earliest instant. Walls come in increasing order, `L` never decreases, and every instant of a later
wall is at least `L(w)`. So once wall `w` is generated, any held instant `<= L(w)` can never be beaten and is safe to
yield. That turns wall-clock order into real-time order exactly where they differ:

```
"0,40 1 * * *" in New York, overlap=all, after 2027-11-07 04:00 UTC (00:00 EDT)
wall 11-07 01:00 -> 05:00Z, 06:00Z   hold both; L = 05:00Z -> yield 01:00 EDT
wall 11-07 01:40 -> 05:40Z, 06:40Z   hold both; L = 05:40Z -> yield 01:40 EDT
wall 11-08 01:00 -> 06:00Z (11-08)   L = 11-08 06:00Z      -> yield 01:00 EST, 01:40 EST (11-07), 01:00 (11-08)
```

A `last` variable drops an instant equal to the one just yielded: in New York on 14 March 2027, `*/15 2 * * *` maps
02:00, 02:15, 02:30 and 02:45, all inside the gap, to the same 03:00 instant, and it runs once (T4). [`iter_before`](../src/cronproof/_search.py#L181) is the
mirror: it starts 24 hours after `before`, releases instants `>= U(w)` (the latest instant of a wall), and gets a
max-heap from `heapq` by storing [`LATEST_FIRST`](../src/cronproof/_search.py#L178)` - instant`. Both drain the heap
when the calendar ends, and [`_start`](../src/cronproof/_search.py#L130) clamps a start that would overflow years
1-9999.

**Invariants:** output strictly increasing in real time (decreasing for `prev`); every output after `after`; no run
between `after` and an output is skipped (every matching wall minute from 24 hours earlier is visited, and nothing is
released early); a schedule that can never run never reaches the search (`Cron` checks
[`can_ever_fire`](../src/cronproof/_days.py#L53) first, N4). **Tested by** the hand-worked cases in
`tests/test_dst.py`, the property tests in `tests/test_properties.py` (every run in a 60-hour window equals the
oracle's, which walks real time one minute at a time), and 7 of the 25 planted bugs, which break exactly these
lines (the wrong pass of an overlap, `>=` for `>`, no 24-hour slack, the heap released in wall order going either
way, no dedup, a skipped day); 2 more break `classify`.

## `certify.py`: check an answer day by day

[`certify`](../src/cronproof/certify.py#L225) is given a schedule, a zone, the two policies, a start, a direction,
`n` and a list of run times, and either returns a `Certificate` or raises `Refused` naming the first problem.

1. [`read`](../src/cronproof/certify.py#L73) is its own small reader: macros from a table, 5 fields, each item a
   number, name, range, step, `L`, `dL` or `d#k`, turned into plain sets; whether a day field starts with `*` or `?`
   (D1). It never shares the engine's parser.
2. Order and count first (V2, V3): every run after the start (before it, for `prev`), strictly increasing, never
   more than `n`.
3. [`_check_span`](../src/cronproof/certify.py#L263) reads every day of the answer's span, from the start to the
   last run (the other way round for `prev`), plus the day before it, skipping whole months the schedule does not
   use. For each day
   [`day_runs`](../src/cronproof/certify.py#L167) asks [`day_matches`](../src/cronproof/certify.py#L129) (D1-D5,
   with its own month lengths and weekday arithmetic), and for every matching hour and minute calls
   [`_readings`](../src/cronproof/certify.py#L143): try fold 0 and fold 1, convert to UTC and back, keep the ones that
   read back as that wall time. Zero readings is a gap, and [`_gap_end`](../src/cronproof/certify.py#L153) bisects
   to the second. Every expected run must be in the answer ("missing run ...") and every given run must be expected
   ("not a run of this schedule"). The day before the start is read because a gap can only move a run later, never
   earlier (Apia's skipped day moves a whole day's runs to the next midnight).
4. If fewer than `n` runs were given, [`_run_beyond`](../src/cronproof/certify.py#L291) must find no other run in
   years 1-9999 (V3). [`can_ever_run`](../src/cronproof/certify.py#L186) answers "never" by testing every day of
   2000-2027, which holds every month length starting on every weekday.

**Why it is independent:** the engine and the checker agree on nothing but the spec, Python's `datetime` and the
zone database.

| | Engine | Checker |
| --- | --- | --- |
| Reading the expression | `_parse.py`, with error columns | `read()`, sets only |
| Which days match | month shapes (length, first weekday), cached | one date at a time |
| Finding runs | jumps months, days, hours; bisects | reads every day in the span, every matching minute |
| DST | compares the offsets of fold 0 and 1 | round-trips each fold |
| Order | heap with a release bound | sorts a set |
| "Never runs" | 7 weekdays x month lengths | every day of 2000-2027 |

A test keeps `certify.py` free of imports from the package. **Tested by** `tests/test_certify.py`: engine and
oracle answers on random schedules near real DST changes must be certified; answers with a run left out, moved,
swapped, repeated or on the wrong pass must be refused; plus Liberia's gap that ends at 00:44:30, Apia's lost day
and the ends of the calendar. `cronproof next ... --certify` runs it on every answer it prints and exits 3 if it is
ever refused.

## Explaining it live (one example, both files)

```console
$ cronproof next "0 0 1 * *" --tz Europe/London --from 2027-03-01T00:00Z -n 1 --certify
2027-04-01T00:00:00+01:00
certified: 1 run; every matching minute of 33 days checked independently
$ python -m cronproof.certify docs/differential/apscheduler-april.json
REFUSED: missing run 2027-04-01T00:00:00+01:00: the schedule runs then, and it lies inside the answer's span
```

The engine got from 1 March to 1 April in three carries of `next_wall` (minute to hour, hour to day, day
to month), not by scanning, and found 1 April's midnight normal (London's
clocks changed on 28 March, at 01:00). The checker read 33 days, 28 February to 1 April, and found the same single
run. APScheduler 3.11.3's answer (1 May and 1 June, from [`tools/apscheduler_april.py`](../tools/apscheduler_april.py))
spans 28 February to 1 June; reading 1 April, the checker finds a run the answer left out and refuses it.
