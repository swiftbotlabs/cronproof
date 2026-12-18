#!/bin/sh
# One command runs every test: ./test.sh
# Makes a local virtualenv (.venv), installs cronproof with its test extras, runs pytest. Extra args go to pytest.
set -e
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
if ! .venv/bin/python -m pip --version >/dev/null 2>&1; then
  rm -rf .venv
  "$PY" -m venv .venv
fi
.venv/bin/python -m pip install --quiet --disable-pip-version-check -e ".[test]"
exec .venv/bin/python -m pytest "$@"
