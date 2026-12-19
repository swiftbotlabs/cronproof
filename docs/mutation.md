# Mutation testing

Produced by `python tools/mutation.py` (mutmut==3.10.0, 2 workers, TZ=Pacific/Chatham, PYTHONHASHSEED=0). Every surviving mutant is listed below with the reason no test can catch it; the tool fails if one is missing from [mutation/equivalent.txt](mutation/equivalent.txt) or if a listed one is now caught.

```
mutants: 3331
killed: 3304 (3266 by a failing test, 37 by a timeout, 1 by a crash)
survived: 27, of which listed as equivalent with a reason: 27
score: 3304/3331 killed; 3331/3331 killed or explained
GATE: PASS
```

| Module | Mutants | Caught | Equivalent |
| --- | --- | --- | --- |
| `cronproof` | 12 | 12 | 0 |
| `cronproof._check` | 251 | 250 | 1 |
| `cronproof._cron` | 91 | 91 | 0 |
| `cronproof._days` | 130 | 128 | 2 |
| `cronproof._explain` | 396 | 395 | 1 |
| `cronproof._parse` | 731 | 731 | 0 |
| `cronproof._search` | 341 | 327 | 14 |
| `cronproof._zone` | 107 | 105 | 2 |
| `cronproof.certify` | 757 | 750 | 7 |
| `cronproof.cli` | 515 | 515 | 0 |

## Equivalent mutants

Each line names the mutant (`mutmut show <name>` prints its diff) and why no input can tell it apart.

- `cronproof._check.x__dst_findings__mutmut_72`: `>` to `>=` between the offsets before and after a change: transitions() reports only changes of the offset, so they are never equal
- `cronproof._days.x_can_ever_fire__mutmut_8`: first weekdays 0-7 instead of 0-6: weekday 7 is Sunday again (days_in_shape works modulo 7), so no new month shape is tried
- `cronproof._days.x_year_types_without_fire__mutmut_9`: months counted from 0: month 0 is in no schedule and has length 0 in calendar.mdays, so the weekday carried into January is unchanged
- `cronproof._explain.x__dom_phrase__mutmut_15`: step check up to day 32 instead of 31: day 32 is reached only with step 31, which leaves a single day, and a step needs at least two
- `cronproof._search.x_iter_after__mutmut_1`: fixed-offset shortcut turned off: the general start, 24 hours earlier, reaches the same runs, only more slowly
- `cronproof._search.x_iter_after__mutmut_11`: `<` to `<=` at offset zero: adding a zero offset cannot overflow, so the fallback limit is never used
- `cronproof._search.x_iter_after__mutmut_49`: `<=` to `<` when releasing held runs: a run equal to the bound waits for the next wall minute (or the end) and comes out in the same order
- `cronproof._search.x_iter_after__mutmut_64`: `>` to `>=` in the end-of-calendar drain: no held run equals one already given (copies come only from a DST gap moving minutes to its end, and those are released at once)
- `cronproof._search.x_iter_after__mutmut_65`: `last = None` in the end-of-calendar drain: the runs held to the end come out in strict order with no copies, so the check it feeds always passes
- `cronproof._search.x_iter_before__mutmut_1`: fixed-offset shortcut turned off: the general start, 24 hours later, reaches the same runs, only more slowly
- `cronproof._search.x_iter_before__mutmut_11`: `>` to `>=` at offset zero: adding a zero offset cannot overflow, so the fallback limit is never used
- `cronproof._search.x_iter_before__mutmut_51`: `>=` to `>` when releasing held runs: a run equal to the bound waits for the next wall minute (or the end) and comes out in the same order
- `cronproof._search.x_iter_before__mutmut_68`: `<` to `<=` in the start-of-calendar drain: no held run equals one already given (copies come only from a DST gap moving minutes to its end, and those are released at once)
- `cronproof._search.x_iter_before__mutmut_69`: `last = None` in the start-of-calendar drain: the runs held to the end come out in strict order with no copies, so the check it feeds always passes
- `cronproof._search.xǁ_Sortedǁdays__mutmut_2`: cache read replaced by None: every lookup recomputes the same days, only more slowly
- `cronproof._search.xǁ_Sortedǁdays__mutmut_3`: cache read with the key None: it never hits, so every lookup recomputes the same days
- `cronproof._search.xǁ_Sortedǁdays__mutmut_5`: cache emptied at 512 entries instead of 513: changes when it is emptied, not the days it returns
- `cronproof._search.xǁ_Sortedǁdays__mutmut_6`: cache emptied at 514 entries instead of 513: changes when it is emptied, not the days it returns
- `cronproof._zone.x__first_true__mutmut_7`: halving with `/` instead of `//`: the half is floored to a whole second straight after, so the second is the same
- `cronproof._zone.x_classify__mutmut_36`: `>` to `>=` against a wall time inside a gap: no instant reads a time inside a gap, so the first instant at or past it is the first instant past it
- `cronproof.certify.x__gap_end__mutmut_23`: `>` to `>=` against the wall time: the wall time lies inside a gap, so no instant ever reads exactly that time
- `cronproof.certify.x_can_ever_run__mutmut_10`: window starts on 2 January 2000: the one day dropped (Saturday 1 January) comes back at the end, Saturday 1 January 2028
- `cronproof.certify.x_can_ever_run__mutmut_16`: window runs backwards from 2000: 1972-1999 is also 28 consecutive Gregorian years, a full cycle of month shapes
- `cronproof.certify.x_can_ever_run__mutmut_19`: one day more (1 January 2028): 2000-2027 already holds every month shape, so an extra day cannot change the answer
- `cronproof.certify.x_can_ever_run__mutmut_8`: window starts in 2001 instead of 2000: 2001-2028 is again 28 consecutive Gregorian years (no century in between), which hold every month shape
- `cronproof.certify.x_can_ever_run__mutmut_9`: window starts on 1 February 2000: its 10227 days still cover 28 consecutive Januaries (2001-2028) and every other month 2000-2027
- `cronproof.certify.x_from_json__mutmut_38`: default zone "UTC" to "utc": the checker reads the name UTC in any case, as the engine does (T1)

## Caught by a timeout or a crash

mutmut stops a mutant when its tests run past 4 times their normal time, and counts a crash of the test process as a catch. `mutmut show <name>` prints the change.

- `cronproof._check.x__dst_findings__mutmut_43` (timeout)
- `cronproof._parse.x__runs__mutmut_16` (timeout)
- `cronproof._parse.x__runs__mutmut_28` (segfault)
- `cronproof._parse.x__starred__mutmut_21` (timeout)
- `cronproof._parse.x__starred__mutmut_25` (timeout)
- `cronproof._parse.x_canonical__mutmut_45` (timeout)
- `cronproof._search.x__last_at_or_before__mutmut_7` (timeout)
- `cronproof._search.x_iter_after__mutmut_10` (timeout)
- `cronproof._search.x_iter_after__mutmut_13` (timeout)
- `cronproof._search.x_iter_after__mutmut_59` (timeout)
- `cronproof._search.x_iter_before__mutmut_10` (timeout)
- `cronproof._search.x_iter_before__mutmut_62` (timeout)
- `cronproof._search.x_next_wall__mutmut_18` (timeout)
- `cronproof._search.x_next_wall__mutmut_34` (timeout)
- `cronproof._search.x_next_wall__mutmut_40` (timeout)
- `cronproof._search.x_next_wall__mutmut_51` (timeout)
- `cronproof._search.x_next_wall__mutmut_56` (timeout)
- `cronproof._search.x_next_wall__mutmut_66` (timeout)
- `cronproof._search.x_next_wall__mutmut_79` (timeout)
- `cronproof._search.x_prev_wall__mutmut_14` (timeout)
- `cronproof._search.x_prev_wall__mutmut_28` (timeout)
- `cronproof._search.x_prev_wall__mutmut_32` (timeout)
- `cronproof._search.x_prev_wall__mutmut_42` (timeout)
- `cronproof._search.x_prev_wall__mutmut_56` (timeout)
- `cronproof._search.x_prev_wall__mutmut_67` (timeout)
- `cronproof._zone.x__first_true__mutmut_2` (timeout)
- `cronproof._zone.x__first_true__mutmut_9` (timeout)
- `cronproof._zone.x_transitions__mutmut_14` (timeout)
- `cronproof._zone.x_transitions__mutmut_8` (timeout)
- `cronproof.certify.x__days__mutmut_19` (timeout)
- `cronproof.certify.x__gap_end__mutmut_11` (timeout)
- `cronproof.certify.x__gap_end__mutmut_20` (timeout)
- `cronproof.certify.x__local_date__mutmut_2` (timeout)
- `cronproof.certify.x__local_date__mutmut_3` (timeout)
- `cronproof.certify.x__local_date__mutmut_4` (timeout)
- `cronproof.certify.x__local_date__mutmut_5` (timeout)
- `cronproof.certify.x__run_beyond__mutmut_16` (timeout)
- `cronproof.cli.x_run__mutmut_62` (timeout)
