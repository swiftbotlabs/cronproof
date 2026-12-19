"""Time limits for the speed tests, in seconds on a laptop.

CRONPROOF_TIME_SCALE multiplies every limit: CI uses 3 (shared runners are slower), the mutation run uses 10 (its
trampolines slow every call), so a limit only fails for a real algorithmic slowdown, such as walking minutes instead
of jumping months, not for a busy machine.
"""

import os

TIME_SCALE = float(os.environ.get("CRONPROOF_TIME_SCALE", "1"))


def limit(seconds: float) -> float:
    return seconds * TIME_SCALE
