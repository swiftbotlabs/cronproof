"""`check`: warnings about a schedule that is valid but probably does not do what its author thinks (SPEC C5)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from ._days import year_types_without_fire
from ._explain import _dom_phrase, _dow_phrase
from ._search import next_wall
from ._zone import to_aware, to_instant, transitions, zone_name

MAX_DST_NOTES = 8


@dataclass(frozen=True)
class Finding:
    level: str   # "error" or "warning"
    code: str
    message: str


def _hm(w: datetime) -> str:
    return f"{w.hour:02d}:{w.minute:02d}"


def check(cron, start: datetime, years: int = 2) -> list:
    f = cron.fields
    out = []
    if not cron.can_fire:
        out.append(Finding("error", "never", "this schedule can never run: no date matches it in any year"))
        return out
    if year_types_without_fire(f):
        runs = cron.take(start, 3)
        when = ", ".join(t.date().isoformat() for t in runs) or "none before year 10000"
        out.append(Finding("warning", "rare", f"this schedule does not run every year; next runs: {when}"))
    dom_restricted, dow_restricted = not f.dom_star, not f.dow_star
    if dom_restricted and dow_restricted:
        out.append(Finding("warning", "or-rule",
                           f"both day fields are set, so cron runs on {_dom_phrase(f)} OR on {_dow_phrase(f, every=True)}, "
                           "not only on days that match both"))
    dom_starred_partial = f.dom_star and (len(f.doms) < 31 or f.dom_last)
    dow_starred_partial = f.dow_star and (len(f.dows) < 7 or f.dow_nth)
    if (dom_starred_partial and dow_restricted) or (dow_starred_partial and dom_restricted):
        field = "day-of-month" if dom_starred_partial else "day-of-week"
        out.append(Finding("warning", "star-step",
                           f"the {field} field starts with '*', so cron treats it as unrestricted and uses the AND "
                           "rule: the job runs only on days that match both day fields"))
    out.extend(_dst_findings(cron, start, years))
    return out


def _dst_findings(cron, start, years):
    t0 = to_instant(start).replace(second=0, microsecond=0)  # whole minutes, so transitions land on whole seconds
    try:
        t1 = t0 + timedelta(days=366 * years)
    except OverflowError:
        return []
    notes = []
    tz = cron.tz
    try:
        changes = transitions(tz, t0, t1)
    except OverflowError:  # local dates past year 9999
        return []
    for when, before, after in changes:
        if len(notes) >= MAX_DST_NOTES:
            break
        local_date = to_aware(when, tz).date().isoformat()
        lo_wall, hi_wall = sorted((when + before, when + after))
        hit = []
        w = next_wall(cron._sorted, lo_wall)
        while w is not None and w < hi_wall:  # a gap or overlap lasts hours at most (a whole day in Apia, 2011)
            hit.append(w)
            w = next_wall(cron._sorted, w + timedelta(minutes=1))
        if not hit:
            continue
        times = ", ".join(_hm(w) for w in hit[:4]) + (" ..." if len(hit) > 4 else "")
        one = len(hit) == 1
        subject = f"the {times} run" if one else f"the runs at {times}"
        span = f"{_hm(lo_wall)}-{_hm(hi_wall - timedelta(minutes=1))}"
        if after > before:  # gap
            if cron.gap == "shift":
                at = to_aware(when, tz).strftime("%H:%M")
                what = f"happens at {at} instead" if one else f"happen once, at {at}"
            else:
                what = "is skipped" if one else "are skipped"
            notes.append(Finding("warning", "dst-gap",
                                 f"{local_date}: {span} does not exist in {zone_name(tz)} (clocks go forward); "
                                 f"{subject} {what}"))
        else:
            if cron.overlap == "first":
                what = "happens once, on the first pass" if one else "each happen once, on the first pass"
            else:
                what = "happens twice, an hour apart" if one else "each happen twice"
                if after - before != timedelta(hours=-1):
                    what = what.replace(", an hour apart", "")
            notes.append(Finding("warning", "dst-overlap",
                                 f"{local_date}: {span} happens twice in {zone_name(tz)} (clocks go back); "
                                 f"{subject} {what}"))
    return notes
