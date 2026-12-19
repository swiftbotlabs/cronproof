"""Environment for tests that run cronproof in a subprocess: the child imports the same copy of the package as the
test process (the checkout, or a mutation-testing copy), not whatever else may be installed."""

import os
from pathlib import Path

import cronproof

PACKAGE_ROOT = str(Path(cronproof.__file__).resolve().parents[1])


def child_env():
    env = dict(os.environ)
    env["PYTHONPATH"] = PACKAGE_ROOT + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env
