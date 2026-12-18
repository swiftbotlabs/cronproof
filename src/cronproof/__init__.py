"""cronproof: cron schedules that stay right across DST changes, checked against a brute-force oracle."""

from ._cron import Cron
from ._parse import CronError

__all__ = ["Cron", "CronError", "parse"]
__version__ = "0.1.0"


def parse(expression: str, tz=None, gap: str = "shift", overlap: str = "first") -> Cron:
    """Parse `expression` (5 fields or a macro) for time zone `tz` (IANA name, tzinfo or None for UTC)."""
    return Cron(expression, tz=tz, gap=gap, overlap=overlap)
