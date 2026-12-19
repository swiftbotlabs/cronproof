#!/usr/bin/env python3
"""Mutation testing of the whole package, and the gate that keeps its score honest.

    python tools/mutation.py                 # copy the code to .mutation/, run mutmut, print the score, gate
    python tools/mutation.py --report-only   # score and gate from the last run, without running again
    python tools/mutation.py --resume        # after changing code or tests: mutmut re-tests only what changed
    python tools/mutation.py --report-only --write docs/mutation.md   # the published report

mutmut (https://github.com/boxed/mutmut) makes one small change at a time to src/cronproof (a `<` becomes `<=`, a
string gains "XX", a number grows by one, an argument becomes None, ...) and runs the tests that reach the changed
function. A mutant is killed when a test fails. A mutant that survives is either a missing test or an equivalent
mutant: a change that no input can tell apart from the original (for example `% 7` becoming `% 8` on a value that is
always below 7). Every surviving mutant must be listed, with a one-line reason, in docs/mutation/equivalent.txt;
this script fails if one is not, and also if a listed mutant is now killed (a stale excuse).

The run is made deterministic: TZ=Pacific/Chatham (UTC+12:45/+13:45) so a mutant that swaps a zone for the machine's
local time behaves the same on every machine and cannot pass by luck on a UTC machine; PYTHONHASHSEED=0; the speed
limits in the tests are scaled by 10 (CRONPROOF_TIME_SCALE) because mutmut's trampolines slow every call.

It needs network access the first time (pip installs mutmut, pytest and hypothesis into .mutation/venv) and takes
about two hours with two workers. Linux and macOS only (mutmut forks); use --python to reuse an environment that
already has mutmut 3.10, and --max-children to change the number of workers (each takes a few hundred MB).
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import venv
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EQUIVALENT = ROOT / "docs" / "mutation" / "equivalent.txt"
MUTMUT = "mutmut==3.10.0"
KILLED = {"killed", "timeout", "segfault"}  # a hang (timeout) or a crashed interpreter also fails the tests
SURVIVED = {"survived", "no tests", "suspicious", "skipped", "check was interrupted by user", "not checked"}
LINE = re.compile(r"^\s*(\S+): (.+?)\s*$")


def load_equivalent(path=EQUIVALENT):
    """{mutant name: reason} from lines `name  reason`; blank lines and # comments are ignored."""
    out = {}
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, *rest = line.split(None, 1)
        reason = rest[0] if rest else ""
        if not reason.strip():
            raise SystemExit(f"{path.name}:{n}: {name} has no reason")
        if name in out:
            raise SystemExit(f"{path.name}:{n}: {name} is listed twice")
        out[name] = reason.strip()
    return out


def gate(statuses: dict, equivalent: dict):
    """(report lines, ok). statuses: {mutant: status}. Fails closed: no mutants at all is a failure too."""
    counts = Counter(statuses.values())
    survivors = sorted(m for m, s in statuses.items() if s in SURVIVED)
    unexplained = [m for m in survivors if m not in equivalent]
    stale = sorted(m for m in equivalent if statuses.get(m) not in SURVIVED)
    unknown = sorted(s for s in counts if s not in KILLED | SURVIVED)
    total = len(statuses)
    caught = sum(counts[s] for s in KILLED)
    lines = [f"mutants: {total}",
             f"killed: {caught} ({counts['killed']} by a failing test, {counts['timeout']} by a timeout, "
             f"{counts['segfault']} by a crash)",
             f"survived: {len(survivors)}, of which listed as equivalent with a reason: {len(survivors) - len(unexplained)}",
             f"score: {caught}/{total} killed; {caught + len(survivors) - len(unexplained)}/{total} killed or "
             f"explained" if total else "score: no mutants"]
    lines += [f"UNEXPLAINED survivor: {m} ({statuses[m]})" for m in unexplained]
    lines += [f"STALE entry in {EQUIVALENT.name} (now {statuses.get(m, 'not generated')}): {m}" for m in stale]
    lines += [f"UNKNOWN status {s!r}" for s in unknown]
    ok = total > 0 and not unexplained and not stale and not unknown
    lines.append("GATE: PASS" if ok else "GATE: FAIL")
    return lines, ok


def read_statuses(work: Path, python: str, env: dict) -> dict:
    p = subprocess.run([python, "-m", "mutmut", "results", "--all", "true"], cwd=work, env=env, capture_output=True,
                       text=True)
    if p.returncode != 0:
        raise SystemExit(f"mutmut results failed:\n{p.stderr}")
    statuses = {}
    for line in p.stdout.splitlines():
        m = LINE.match(line)
        if m and "__mutmut_" in m.group(1):
            statuses[m.group(1)] = m.group(2)
    return statuses


def prepare(work: Path, python: str | None, resume: bool = False) -> str:
    if work.exists():
        shutil.rmtree(work / "src", ignore_errors=True)
        shutil.rmtree(work / "tests", ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / "src", work / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
    shutil.copytree(ROOT / "tests", work / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ROOT / "pyproject.toml", work / "pyproject.toml")
    if not resume:
        shutil.rmtree(work / "mutants", ignore_errors=True)  # a fresh run: no cached results
    if python:
        return python
    env_dir = work / "venv"
    py = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not py.exists():
        venv.EnvBuilder(with_pip=True).create(env_dir)
        subprocess.run([str(py), "-m", "pip", "install", "--quiet", MUTMUT, "pytest>=7", "hypothesis>=6.80"],
                       check=True)
    return str(py)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--work", type=Path, default=ROOT / ".mutation", help="work directory (default .mutation/)")
    ap.add_argument("--python", help="a Python that already has mutmut 3.10, pytest and hypothesis")
    ap.add_argument("--max-children", type=int, default=2, help="parallel workers (default 2)")
    ap.add_argument("--report-only", action="store_true", help="score the last run without running again")
    ap.add_argument("--resume", action="store_true", help="keep earlier results; mutmut re-tests what changed")
    ap.add_argument("--write", type=Path, help="also write the report as Markdown to this file")
    args = ap.parse_args(argv)
    env = dict(os.environ, TZ="Pacific/Chatham", PYTHONHASHSEED="0", CRONPROOF_TIME_SCALE="10",
               PYTHONDONTWRITEBYTECODE="1")
    env.pop("CRONPROOF_DEEP", None)
    if args.report_only:
        python = args.python or str(args.work / "venv" / "bin" / "python")
    else:
        python = prepare(args.work, args.python, args.resume)
        run = subprocess.run([python, "-m", "mutmut", "run", "--max-children", str(args.max_children)],
                             cwd=args.work, env=env)
        if run.returncode != 0:
            print(f"mutmut run exited with {run.returncode}", file=sys.stderr)
            return 2
    statuses = read_statuses(args.work, python, env)
    equivalent = load_equivalent()
    lines, ok = gate(statuses, equivalent)
    print("\n".join(lines))
    if args.write:
        args.write.write_text(markdown(statuses, equivalent, lines), encoding="utf-8")
    return 0 if ok else 1


def markdown(statuses: dict, equivalent: dict, lines: list) -> str:
    by_module = Counter(m.split(".x")[0] for m in statuses)
    caught = Counter(m.split(".x")[0] for m, s in statuses.items() if s in KILLED)
    out = ["# Mutation testing", "",
           f"Produced by `python tools/mutation.py` ({MUTMUT}, 2 workers, TZ=Pacific/Chatham, PYTHONHASHSEED=0). "
           "Every surviving mutant is listed below with the reason no test can catch it; the tool fails if one is "
           "missing from [mutation/equivalent.txt](mutation/equivalent.txt) or if a listed one is now caught.", "",
           "```", *lines, "```", "", "| Module | Mutants | Caught | Equivalent |", "| --- | --- | --- | --- |"]
    for mod in sorted(by_module):
        eq = sum(1 for m in equivalent if m.split(".x")[0] == mod)
        out.append(f"| `{mod}` | {by_module[mod]} | {caught[mod]} | {eq} |")
    out += ["", "## Equivalent mutants", "",
            "Each line names the mutant (`mutmut show <name>` prints its diff) and why no input can tell it apart.", ""]
    out += [f"- `{name}`: {reason}" for name, reason in sorted(equivalent.items())]
    stopped = sorted(m for m, s in statuses.items() if s in ("timeout", "segfault"))
    if stopped:
        out += ["", "## Caught by a timeout or a crash", "",
                "mutmut stops a mutant when its tests run past 4 times their normal time, and counts a crash of the "
                "test process as a catch. `mutmut show <name>` prints the change.", ""]
        out += [f"- `{m}` ({statuses[m]})" for m in stopped]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    sys.exit(main())
