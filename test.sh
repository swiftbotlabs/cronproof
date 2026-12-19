#!/bin/sh
# Same as `python3 test.py` (which also works on Windows): makes .venv, installs the test extras, runs pytest.
cd "$(dirname "$0")" || exit 2
exec "${PYTHON:-python3}" test.py "$@"
