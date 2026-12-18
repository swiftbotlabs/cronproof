"""Keep tools/plant_bugs.py honest: every planted bug must still apply to the current code (a bug whose text no
longer exists would be 'caught' by nothing and prove nothing)."""

import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("plant_bugs", os.path.join(ROOT, "tools", "plant_bugs.py"))
plant_bugs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plant_bugs)


def test_every_planted_bug_applies_exactly_once():
    assert len(plant_bugs.BUGS) >= 20
    for file, old, new, why in plant_bugs.BUGS:
        with open(os.path.join(ROOT, file), encoding="utf-8") as fh:
            assert fh.read().count(old) == 1, why
        assert old != new, why
