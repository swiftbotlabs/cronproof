"""Hypothesis strategies: valid cron text from the SPEC grammar, zones, and start instants near DST changes."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones

from hypothesis import strategies as st

UTC = timezone.utc

DST_ZONES = [
    "America/New_York", "Europe/London", "Europe/Dublin", "Australia/Lord_Howe", "America/Santiago",
    "Pacific/Apia", "Pacific/Chatham", "America/Havana", "Asia/Tehran", "Africa/Casablanca", "America/St_Johns",
    "Australia/Adelaide", "Europe/Chisinau", "Asia/Gaza", "America/Asuncion", "Antarctica/Troll", "America/Nuuk",
]
ALL_ZONES = sorted(z for z in available_timezones() if not z.startswith(("SystemV/", "posix", "right")))

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
DAYS = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]


@st.composite
def _value(draw, n, names=None):
    """The number n, sometimes as a name (any case) or with a leading zero."""
    if names and draw(st.booleans()):
        name = names[n - 1] if len(names) == 12 else names[n % 7]
        return draw(st.sampled_from([name, name.lower(), name.title()]))
    if draw(st.integers(0, 9)) == 0:
        return "0" + str(n)
    return str(n)


@st.composite
def item(draw, lo, hi, names=None, star_ok=True):
    kind = draw(st.sampled_from(["value", "range", "rangestep", "valuestep", "star", "starstep"]
                                if star_ok else ["value", "range", "rangestep", "valuestep"]))
    if kind == "star":
        return "*"
    if kind == "starstep":
        return f"*/{draw(st.integers(1, hi - lo + 2))}"
    a = draw(st.integers(lo, hi))
    if kind == "value":
        return draw(_value(a, names))
    if kind == "valuestep":
        return f"{a}/{draw(st.integers(1, hi - lo + 2))}"
    b = draw(st.integers(a, hi))
    rng = f"{draw(_value(a, names))}-{draw(_value(b, names))}"
    if kind == "rangestep":
        rng += f"/{draw(st.integers(1, hi - lo + 2))}"
    return rng


@st.composite
def field(draw, lo, hi, names=None, extra=()):
    n = draw(st.integers(1, 3))
    first = draw(st.one_of(item(lo, hi, names), *[st.just(e) for e in extra]) if extra else item(lo, hi, names))
    rest = [draw(st.one_of(item(lo, hi, names, star_ok=False), *[st.just(e) for e in extra])
                 if extra else item(lo, hi, names, star_ok=False)) for _ in range(n - 1)]
    return ",".join([first] + rest)


def _dow_specials():
    return st.one_of(
        st.builds(lambda d, k: f"{d}#{k}", st.integers(0, 7), st.integers(1, 5)),
        st.builds(lambda d: f"{d}L", st.integers(0, 7)),
        st.just("?"),
    )


@st.composite
def expressions(draw, dense=False):
    """Valid 5-field expressions. dense=True keeps hours and minutes busy so short windows see many fires."""
    if dense:
        minute = draw(st.sampled_from(["*", "*/5", "*/15", "0,30", "*/7", "10-20", "0", "59"]))
        hour = draw(st.sampled_from(["*", "0-4", "1,2,3", "*/2", "2", "0", "23", "1-3/1"]))
    else:
        minute = draw(field(0, 59))
        hour = draw(field(0, 23))
    dom = draw(st.one_of(st.just("*"), st.just("?"), field(1, 31),
                         st.builds(lambda f: f + ",L", field(1, 31)), st.just("L")))
    month = draw(st.one_of(st.just("*"), field(1, 12, MONTHS)))
    dow = draw(st.one_of(st.just("*"), field(0, 7, DAYS), _dow_specials(),
                         st.builds(lambda a, b: a + "," + b, field(0, 7, DAYS), _dow_specials())))
    sep = draw(st.sampled_from([" ", "  ", "\t"]))
    return sep.join([minute, hour, dom, month, dow])


def offset_changes(zone_name, year):
    """Transition instants (UTC) of a zone in a year, found by probing every 6 hours and bisecting."""
    return list(_offset_changes(zone_name, year))


@lru_cache(maxsize=None)
def _offset_changes(zone_name, year):
    tz = ZoneInfo(zone_name)
    t = datetime(year, 1, 1, tzinfo=UTC)
    end = datetime(year + 1, 1, 1, tzinfo=UTC)
    step = timedelta(hours=6)
    out = []
    while t < end:
        if t.astimezone(tz).utcoffset() != (t + step).astimezone(tz).utcoffset():
            lo, hi = t, t + step
            while hi - lo > timedelta(minutes=1):
                mid = lo + (hi - lo) / 2
                if mid.astimezone(tz).utcoffset() == lo.astimezone(tz).utcoffset():
                    lo = mid
                else:
                    hi = mid
            out.append(hi.replace(second=0, microsecond=0))
        t += step
    return tuple(out)


@st.composite
def start_instants(draw, zone_name):
    """Mostly near a DST change in the zone (where bugs live), sometimes anywhere in 1975..2095."""
    year = draw(st.integers(1975, 2095))
    changes = offset_changes(zone_name, year)
    if changes and draw(st.integers(0, 3)) > 0:
        base = draw(st.sampled_from(changes))
        delta = draw(st.integers(-36 * 60, 36 * 60))
        sec = draw(st.sampled_from([0, 0, 0, 1, 30, 59]))
        return base + timedelta(minutes=delta, seconds=sec)
    return datetime(year, 1, 1, tzinfo=UTC) + timedelta(minutes=draw(st.integers(0, 365 * 24 * 60)))


zones = st.one_of(st.sampled_from(DST_ZONES), st.sampled_from(DST_ZONES), st.sampled_from(ALL_ZONES))
policies = st.fixed_dictionaries({"gap": st.sampled_from(["shift", "skip"]),
                                  "overlap": st.sampled_from(["first", "all"])})
