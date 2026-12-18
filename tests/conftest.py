"""Hypothesis profiles.

default: 300-2000 examples per property, derandomized, so every judge's run checks the same cases and a failure
          is reproducible.
deep:    CRONPROOF_DEEP=1 ./test.sh  -> random seeds and 10x the examples (several minutes).
"""

import os

from hypothesis import settings

settings.register_profile("default", derandomize=True, database=None)
settings.register_profile("deep", derandomize=False, database=None)  # example counts x10: test_properties.SCALE
settings.load_profile("deep" if os.environ.get("CRONPROOF_DEEP") else "default")
