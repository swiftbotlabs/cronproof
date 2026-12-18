"""Parse a cron expression into sets of allowed values (SPEC rules P1-P10).

The parser is a small hand-written scanner rather than one big regular expression, so that every error can point at
the exact column that caused it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_LEN = 1024  # P2
_ALLOWED = re.compile(r"[A-Za-z0-9 \t*,\-/@#?]")  # P3
_DIGITS = re.compile(r"[0-9]+")  # ASCII only: str.isdigit() would accept '٣' and '３'
_NAME = re.compile(r"[A-Za-z]+")
_EDGE_WS = " \t\r\n"


class CronError(ValueError):
    """A cron expression that breaks the spec. `column` is a 0-based index into the original string."""

    def __init__(self, message: str, expression: str = "", column: int | None = None):
        self.message = message
        self.expression = expression
        self.column = column
        where = f" (column {column + 1})" if column is not None else ""
        super().__init__(message + where)

    def caret(self) -> str:
        """The expression with a caret under the bad column, for command-line output."""
        if self.column is None or not self.expression or len(self.expression) > 200:
            return ""
        shown = self.expression.replace("\t", " ").replace("\r", " ").replace("\n", " ")
        return f"  {shown}\n  {' ' * self.column}^"


MONTH_NAMES = {n: i + 1 for i, n in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}
DAY_NAMES = {n: i for i, n in enumerate(["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"])}

MACROS = {  # P9
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}


@dataclass(frozen=True)
class _FieldSpec:
    name: str
    lo: int
    hi: int
    names: dict


FIELDS = (
    _FieldSpec("minute", 0, 59, {}),
    _FieldSpec("hour", 0, 23, {}),
    _FieldSpec("day-of-month", 1, 31, {}),
    _FieldSpec("month", 1, 12, MONTH_NAMES),
    _FieldSpec("day-of-week", 0, 7, DAY_NAMES),
)
MINUTE, HOUR, DOM, MONTH, DOW = range(5)


@dataclass(frozen=True)
class Fields:
    """The parsed schedule. Day-of-week values use cron numbering: 0 = Sunday .. 6 = Saturday."""

    minutes: frozenset
    hours: frozenset
    doms: frozenset          # plain day-of-month numbers
    dom_last: bool           # `L` in day-of-month (D4)
    months: frozenset
    dows: frozenset          # plain weekdays, 7 already folded into 0
    dow_nth: frozenset       # (weekday, k) for `d#k`, k in 1..5; (weekday, -1) for `dL` (D5)
    dom_star: bool           # D1: field text starts with `*` or `?`
    dow_star: bool


def _err(msg: str, expr: str, col: int) -> CronError:
    return CronError(msg, expr, col)


def _value(text: str, col: int, spec: _FieldSpec, expr: str) -> int:
    """One number or name, checked against the field range (P5, P6, P8)."""
    if not text:
        raise _err(f"missing value in {spec.name}", expr, col)
    if _DIGITS.fullmatch(text):
        n = int(text)  # exact for any length; checked below, so no overflow (P5)
        if not spec.lo <= n <= spec.hi:
            raise _err(f"{spec.name} value {text} is out of range {spec.lo}-{spec.hi}", expr, col)
        return n
    if _NAME.fullmatch(text):
        up = text.upper()
        if up in spec.names:
            return spec.names[up]
        if not spec.names:
            raise _err(f"{spec.name} does not accept names: {text!r}", expr, col)
        short = up[:3]
        if len(up) > 3 and short in spec.names:
            raise _err(f"use the three-letter name {short!r}, not {text!r}", expr, col)
        raise _err(f"unknown {spec.name} name {text!r}", expr, col)
    raise _err(f"bad {spec.name} value {text!r}", expr, col)


def _item(text: str, col: int, idx: int, expr: str):
    """Parse one comma-separated item. Returns (set of values, set of nth specials, dom_last flag)."""
    spec = FIELDS[idx]
    up = text.upper()

    # P8 specials: L in day-of-month; dL and d#k in day-of-week.
    if idx == DOM and up == "L":
        return set(), set(), True
    if "#" in text:
        if idx != DOW:
            raise _err(f"'#' is only allowed in day-of-week", expr, col + text.index("#"))
        day_txt, _, k_txt = text.partition("#")
        if "/" in text or "-" in text:
            raise _err("'d#k' cannot have a range or a step", expr, col)
        day = _value(day_txt, col, spec, expr) % 7
        kcol = col + len(day_txt) + 1
        if not _DIGITS.fullmatch(k_txt):
            raise _err("'#' needs a week number 1-5 after it", expr, kcol)
        k = int(k_txt)
        if not 1 <= k <= 5:
            raise _err(f"week number {k_txt} is out of range 1-5", expr, kcol)
        return set(), {(day, k)}, False
    if idx == DOW and len(up) >= 2 and up.endswith("L") and "/" not in text and "-" not in text:
        day = _value(text[:-1], col, spec, expr) % 7
        return set(), {(day, -1)}, False

    base, slash, step_txt = text.partition("/")
    if "/" in step_txt:
        raise _err("only one '/' is allowed in an item", expr, col + len(base) + 1 + step_txt.index("/"))
    step = 1
    if slash:
        scol = col + len(base) + 1
        if not step_txt:
            raise _err("missing step after '/'", expr, scol)
        if not _DIGITS.fullmatch(step_txt):
            raise _err(f"step must be a number, not {step_txt!r}", expr, scol)
        step = int(step_txt)
        if step == 0:
            raise _err("step must be at least 1", expr, scol)

    if base in ("*", "?"):
        if base == "?" and idx not in (DOM, DOW):
            raise _err("'?' is only allowed in the day fields", expr, col)
        lo, hi = spec.lo, spec.hi
    elif base == "":
        raise _err(f"missing value in {spec.name}", expr, col)
    else:
        lo_txt, dash, hi_txt = base.partition("-")
        lo = _value(lo_txt, col, spec, expr)
        if dash:
            if "-" in hi_txt:
                raise _err("only one '-' is allowed in a range", expr, col + len(lo_txt) + 1 + hi_txt.index("-"))
            hcol = col + len(lo_txt) + 1
            hi = _value(hi_txt, hcol, spec, expr)
            if idx == DOW and hi == 0 and lo > 0 and hi_txt.upper() == "SUN":
                hi = 7  # P8: MON-SUN runs to the Sunday at the end of the week
            if lo > hi:
                raise _err(f"range {base} is reversed; ranges do not wrap, write it as two parts "
                           f"(for example {lo_txt}-{spec.hi},{spec.lo}-{hi_txt})", expr, col)
        else:
            hi = spec.hi if slash else lo  # P7: a/n means a-max/n
    values = set(range(lo, hi + 1, step))
    if idx == DOW:
        values = {v % 7 for v in values}  # 7 is Sunday
    return values, set(), False


def _field(text: str, col: int, idx: int, expr: str):
    values, nth, last = set(), set(), False
    pos = 0
    for part in text.split(","):
        if part == "":
            raise _err(f"empty item in {FIELDS[idx].name}", expr, col + pos)
        v, n, l = _item(part, col + pos, idx, expr)
        values |= v
        nth |= n
        last = last or l
        pos += len(part) + 1
    return values, nth, last


def _split(expr: str):
    """Split on runs of spaces/tabs, keeping each field's column. Ends are already known to be trimmed."""
    out = []
    for m in re.finditer(r"[^ \t]+", expr):
        out.append((m.group(), m.start()))
    return out


def parse_fields(expr) -> Fields:
    if not isinstance(expr, str):  # P1
        raise TypeError(f"cron expression must be a str, not {type(expr).__name__}")
    if len(expr) > MAX_LEN:  # P2
        raise CronError(f"expression is longer than {MAX_LEN} characters", "", None)
    stripped = expr.strip(_EDGE_WS)
    offset = len(expr) - len(expr.lstrip(_EDGE_WS))
    for i, ch in enumerate(stripped):  # P3
        if not _ALLOWED.fullmatch(ch):
            shown = ch if ch.isprintable() and not ch.isspace() else f"U+{ord(ch):04X}"
            raise CronError(f"character {shown!r} is not allowed", expr, offset + i)
    if not stripped:
        raise CronError("expression is empty", expr, None)

    parts = [(t, c + offset) for t, c in _split(stripped)]
    if parts[0][0].startswith("@"):  # P9
        name, col = parts[0]
        if len(parts) > 1:
            raise CronError(f"nothing may follow the macro {name}", expr, parts[1][1])
        low = name.lower()
        if low == "@reboot":
            raise CronError("@reboot has no time, so it has no next run", expr, col)
        if low not in MACROS:
            raise CronError(f"unknown macro {name!r}", expr, col)
        return parse_fields(MACROS[low])
    for t, c in parts:
        if "@" in t:
            raise CronError("'@' is only allowed at the start of a macro", expr, c + t.index("@"))
    if len(parts) != 5:  # P4
        hint = " (seconds and year fields are not supported)" if len(parts) in (6, 7) else ""
        col = parts[5][1] if len(parts) > 5 else None
        raise CronError(f"expected 5 fields, got {len(parts)}{hint}", expr, col)

    parsed = [_field(t, c, i, expr) for i, (t, c) in enumerate(parts)]
    return Fields(
        minutes=frozenset(parsed[MINUTE][0]),
        hours=frozenset(parsed[HOUR][0]),
        doms=frozenset(parsed[DOM][0]),
        dom_last=parsed[DOM][2],
        months=frozenset(parsed[MONTH][0]),
        dows=frozenset(parsed[DOW][0]),
        dow_nth=frozenset(parsed[DOW][1]),
        dom_star=parts[DOM][0][0] in "*?",
        dow_star=parts[DOW][0][0] in "*?",
    )


# ---- canonical form (P10) ----

def _runs(values):
    """Compress sorted ints into 'a', 'a,b' and 'a-b' pieces (runs of 3 or more become ranges)."""
    vals = sorted(values)
    out, i = [], 0
    while i < len(vals):
        j = i
        while j + 1 < len(vals) and vals[j + 1] == vals[j] + 1:
            j += 1
        if j - i >= 2:
            out.append(f"{vals[i]}-{vals[j]}")
            i = j + 1
        else:
            out.append(str(vals[i]))
            i += 1
    return out


def _plain(values, lo, hi):
    if set(values) == set(range(lo, hi + 1)):
        return f"{lo}-{hi}" if hi > lo else str(lo)
    return ",".join(_runs(values))


def _starred(values, lo, hi):
    """A day field that must keep its leading '*' (D1). Its value set always contains `lo`.

    Prints the smallest step whose '*/step' values are all in the set, then whatever is left over.
    """
    vals = set(values)
    if vals == set(range(lo, hi + 1)):
        return "*"
    for step in range(2, hi - lo + 2):
        covered = set(range(lo, hi + 1, step))
        if covered <= vals:
            rest = sorted(vals - covered)
            return f"*/{step}" + ("," + ",".join(_runs(rest)) if rest else "")
    raise AssertionError("unreachable: step hi-lo+1 always covers just lo")  # pragma: no cover


def canonical(f: Fields) -> str:
    minute = "*" if f.minutes == frozenset(range(60)) else ",".join(_runs(f.minutes))
    hour = "*" if f.hours == frozenset(range(24)) else ",".join(_runs(f.hours))
    month = "*" if f.months == frozenset(range(1, 13)) else ",".join(_runs(f.months))

    if f.dom_star:
        dom = _starred(f.doms, 1, 31)
        dom_extra = ["L"] if f.dom_last else []
        dom = ",".join([dom] + dom_extra)
    else:
        pieces = [_plain(f.doms, 1, 31)] if f.doms else []
        dom = ",".join(pieces + (["L"] if f.dom_last else []))

    nth = [f"{d}L" if k == -1 else f"{d}#{k}" for d, k in sorted(f.dow_nth, key=lambda x: (x[0], 9 if x[1] == -1 else x[1]))]
    if f.dow_star:
        dow = ",".join([_starred(f.dows, 0, 6)] + nth)
    else:
        pieces = [_plain(f.dows, 0, 6)] if f.dows else []
        dow = ",".join(pieces + nth)
    return " ".join([minute, hour, dom, month, dow])
