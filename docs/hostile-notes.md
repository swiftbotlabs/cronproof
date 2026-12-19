## Every DIFFERS row, explained

The reference is cron(8): the rules in SPEC.md, which follow the cron daemon, and, for the day rules, the real
cronie 1.7.2 daemon run on a fake clock (next section). Each line below was run in a fresh interpreter in the
sandbox, with `from datetime import datetime, timezone; utc = timezone.utc` and the library imported.

**APScheduler 3.11.3 drops `#k` after a weekday name without an error.** `FRI#2` (second Friday) becomes every
Friday, and `MON#9`, a week that does not exist, is accepted too. With a number instead of a name, the same
field is rejected, so a user cannot tell from the outcome which form is safe:

```python
>>> CronTrigger.from_crontab('0 0 * * FRI#2', timezone='UTC')
<CronTrigger (month='*', day='*', day_of_week='fri', hour='0', minute='0', timezone='UTC')>
>>> CronTrigger.from_crontab('0 0 * * MON#9', timezone='UTC')
<CronTrigger (month='*', day='*', day_of_week='mon', hour='0', minute='0', timezone='UTC')>
>>> CronTrigger.from_crontab('0 0 * * 5#2', timezone='UTC')
ValueError: Unrecognized expression "5#2" for field "day_of_week"
```

cronproof reads `FRI#2` as the second Friday and rejects `MON#9` with "week number 9 is out of range 1-5"
(column 13).

**APScheduler 3.11.3 leaves out runs and moves runs around DST changes.** The London monthly job loses
1 April 2027, a midnight that exists once (the clocks change at 01:00 on 28 March). The other two place a run
from inside a skipped stretch at its old-offset reading, later than cron would: New York 03:30 instead of 03:00,
and in Samoa, which skipped 30 December 2011 entirely, 12:00 on 31 December instead of 00:00 (12 hours late):

```python
>>> CronTrigger.from_crontab('0 0 1 * *', timezone='Europe/London').get_next_fire_time(None, datetime(2027, 3, 27, 19, tzinfo=utc))
datetime.datetime(2027, 5, 1, 0, 0, tzinfo=zoneinfo.ZoneInfo(key='Europe/London'))
>>> CronTrigger.from_crontab('30 2 * * *', timezone='America/New_York').get_next_fire_time(None, datetime(2027, 3, 14, 1, tzinfo=utc))
datetime.datetime(2027, 3, 14, 2, 30, tzinfo=zoneinfo.ZoneInfo(key='America/New_York'))   # 07:30 UTC = 03:30 EDT
>>> CronTrigger.from_crontab('0 12 30 12 *', timezone='Pacific/Apia').get_next_fire_time(None, datetime(2011, 12, 1, tzinfo=utc))
datetime.datetime(2011, 12, 30, 12, 0, tzinfo=zoneinfo.ZoneInfo(key='Pacific/Apia'))      # a wall time that never existed
```

**In a running scheduler, APScheduler 3.11.3 loses 1 April every year.** After each run, its scheduler asks the
trigger for the next run after the one it just made (`apscheduler/schedulers/base.py`, `_process_jobs`:
`job.trigger.get_next_fire_time(run_times[-1], now)`). For `0 0 1 * *` in Europe/London the answer after the 1 March
run is 1 May. [tools/apscheduler_april.py](../tools/apscheduler_april.py) asks exactly that, month after month:
1 April is missing in every year from 2024 to 2029, in Europe/Berlin and America/New_York too; Australia/Sydney
loses 1 November (in 5 of those years; not in 2028), and Asia/Tokyo, which has no DST, loses nothing. A real
`BackgroundScheduler`, started on a libfaketime clock at 23:59:50 UTC on 28 February 2027, ran the job at midnight
and stored 1 May as its next run:

```console
$ FAKETIME="@2027-02-28 23:59:50" TZ=UTC LD_PRELOAD=/path/to/libfaketimeMT.so.1 python tools/apscheduler_april.py --vendor DIR --live
clock 2027-02-28T23:59:50+00:00; next run 2027-03-01T00:00:00+00:00
ran; next run 2027-05-01T00:00:00+01:00
```

Across the 168 DST cases of the differential run ([differential/README.md](differential/README.md)), APScheduler
leaves out a run in 16 and places a run late in 6; croniter and cronproof get all 168 right.

**APScheduler matches both day fields (AND) in every case**, so `0 0 13 * FRI` runs only on a Friday the 13th
(next: 13 August 2027), `0 0 31 2 MON` never runs, and `0 0 1-31/2 * MON` runs only on odd-dated Mondays. cron
runs these on either kind of day. And it numbers weekdays from Monday = 0, so in `0 0 * * */2` the `*/2` means
Monday, Wednesday, Friday and Sunday, not Sunday, Tuesday, Thursday and Saturday.

**croniter 8.0.0 uses the OR rule for `0 0 */2 * MON`**, so it runs on every odd day and every Monday (first:
Sunday 3 January 2027). cron(8) treats a day field that starts with `*`, even `*/2`, as unrestricted for this rule
and requires both: the real daemon runs that job on odd-dated Mondays only (11 January, 1 February), as cronproof
does. `cronproof check` warns about exactly this (`star-step`).

```python
>>> croniter('0 0 */2 * MON', datetime(2027, 1, 1, tzinfo=utc)).get_next(datetime)
datetime.datetime(2027, 1, 3, 0, 0, tzinfo=datetime.timezone.utc)
```

The **rejects** rows are syntax the library does not take (`L`, `5L`, `1#5`; APScheduler also refuses steps larger
than the field), not wrong answers. APScheduler does find that `0 0 30 2 *` never runs, after about 118 ms of
searching; cronproof answers in under 0.1 ms because it decides "never" from the shapes a month can have (its
possible lengths and the weekday it starts on), and the checker confirms it its own way, by testing every day of
2000-2027 (28 years hold every month in every length, starting on every weekday).

## The real cron daemon on the day rules

`python tools/cronie/run.py days WORK docs/differential/cronie-days.md` runs Ubuntu's cronie 1.7.2 daemon (crond)
inside bwrap with libfaketime, from 23:58:30 to 00:01:30 around six midnights, with five schedules in its crontab,
and records which jobs it starts. It also asks cronie's own `cronnext` tool, and cronproof. Result:
[differential/cronie-days.md](differential/cronie-days.md): **cronproof agrees with crond on all 30 questions.
cronnext, the next-run tool shipped in the same cronie package, disagrees with its own daemon on 5**: it says
`0 0 */2 * MON` runs on Monday 4 January (crond does not, the 4th is even) and that `0 0 * * */2` runs every day
(crond runs it on Sunday, Tuesday, Thursday and Saturday only).
