#!/usr/bin/env python3
"""One command runs every test, on Linux, macOS and Windows:

    python test.py            (python3 on most Linux and macOS machines)

It makes a local virtual environment in .venv, installs cronproof with its test extras (pytest and Hypothesis from
PyPI) and runs the whole suite. Extra arguments go to pytest: `python test.py -k dst -x`. The exit code is pytest's.
Only the standard library is used here, so this file runs on a bare Python 3.11 or newer.
"""

import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
MIN_PYTHON = (3, 11)


def venv_python() -> Path:
    if os.name == "nt":
        return VENV / "Scripts" / "python.exe"
    return VENV / "bin" / "python"


def works(python: Path) -> bool:
    if not python.exists():
        return False
    probe = subprocess.run([str(python), "-m", "pip", "--version"], capture_output=True)
    return probe.returncode == 0


def main(args) -> int:
    if sys.version_info < MIN_PYTHON:
        print(f"test.py: cronproof needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer, this is "
              f"{sys.version.split()[0]}", file=sys.stderr)
        return 2
    os.chdir(ROOT)
    python = venv_python()
    if not works(python):
        print(f"test.py: making a virtual environment in {VENV.name}", flush=True)
        venv.EnvBuilder(with_pip=True, clear=True).create(VENV)
    print("test.py: installing cronproof and its test extras (pytest, hypothesis)", flush=True)
    install = subprocess.run([str(python), "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                              "-e", ".[test]"])
    if install.returncode != 0:
        print("test.py: pip install failed (it needs network access to PyPI for pytest and hypothesis)",
              file=sys.stderr)
        return install.returncode
    print(f"test.py: running pytest {' '.join(args)}".rstrip(), flush=True)
    return subprocess.run([str(python), "-m", "pytest", *args]).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
