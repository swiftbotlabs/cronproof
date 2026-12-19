#!/usr/bin/env python3
"""Plant one realistic bug at a time in a copy of the code and check that the test suite catches it.

    python3 tools/plant_bugs.py            # all bugs, about 2-4 minutes
    python3 tools/plant_bugs.py 3 7        # only bugs 3 and 7

A test suite that passes is only half the evidence; this is the other half: each bug below is a mistake a cron
library has made or could easily make, and the suite must fail for every one of them. The copy lives in a temporary
folder, so the real source is never touched. Exit code 1 if any planted bug survives.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (file, exact text, replacement, what the bug is)
BUGS = [
    ("src/cronproof/_search.py", "return inst, inst[:1]", "return inst, inst[-1:]",
     "T3: overlap='first' fires on the second pass"),
    ("src/cronproof/_zone.py", "    return GAP, (hi,)", "    return GAP, (a,)",
     "T2: a time in a gap is read with the new offset, so it fires an hour early"),
    ("src/cronproof/_parse.py", 'dom_star=parts[DOM][0].startswith(("*", "?")),', 'dom_star=parts[DOM][0] in ("*", "?"),',
     "D1: '*/2' in day-of-month is treated as restricted (OR rule instead of Vixie's AND)"),
    ("src/cronproof/_days.py", "    if f.dom_star or f.dow_star:", "    if f.dom_star and f.dow_star:",
     "D2/D3: AND only when both day fields are starred"),
    ("src/cronproof/_parse.py", "values = {v % 7 for v in values}", "values = set(values)",
     "P6: day-of-week 7 is not folded into Sunday"),
    ("src/cronproof/_days.py", "dom_days.add(length)  # D4", "dom_days.add(31)  # D4",
     "D4: 'L' is always the 31st"),
    ("src/cronproof/_days.py", "day = first + 7 * ((length - first) // 7)",
     "day = first + 7 * ((length - first - 1) // 7)", "D5: 'dL' misses the last weekday when it is the last day"),
    ("src/cronproof/_days.py", "length = 29 if (m == 2 and leap) else calendar.mdays[m]", "length = calendar.mdays[m]",
     "N4: the never-fires check forgets leap years, so Feb 29 never runs"),
    ("src/cronproof/_parse.py", "hi = spec.hi if slash else lo  # P7", "hi = lo  # P7",
     "P7: 'a/n' means only a"),
    ("src/cronproof/_parse.py", "values = set(range(lo, hi + 1, step))", "values = set(range(lo, hi, step))",
     "P5: ranges lose their last value"),
    ("src/cronproof/_search.py", "            if inst > after:", "            if inst >= after:",
     "N1: next(t) can return t itself"),
    ("src/cronproof/_search.py", "w = _start(after, -SLACK, WALL_MIN)", "w = _start(after, timedelta(0), WALL_MIN)",
     "N1: the scan starts at the UTC clock reading instead of up to 24 h earlier"),
    ("src/cronproof/_search.py", "while heap and heap[0] <= low:", "while heap:",
     "T4: instants are emitted in wall-clock order, not real-time order"),
    ("src/cronproof/_search.py", "while heap and LATEST_FIRST - heap[0] >= high:", "while heap:",
     "T4: prev() emits in wall-clock order"),
    ("src/cronproof/_search.py", """                inst = heapq.heappop(heap)
                if last is None or inst > last:""", """                inst = heapq.heappop(heap)
                if True:""", "T4: a shifted gap run and the real run after the gap both fire"),
    ("src/cronproof/_zone.py", "    a, b = sorted((wall - off0, wall - off1))", "    b, a = sorted((wall - off0, wall - off1))",
     "T3: the two passes of an overlap are swapped (fold=0 read as the later one)"),
    ("src/cronproof/_parse.py", "    if len(expr) > MAX_LEN:  # P2", "    if False:  # P2",
     "P2: no size limit"),
    ("src/cronproof/_parse.py", "            if lo > hi:", "            if False:",
     "P6: reversed ranges are silently empty"),
    ("src/cronproof/_parse.py", "                hi = 7  # P8", "                pass  # P8",
     "P8: MON-SUN is rejected as reversed"),
    ("src/cronproof/_parse.py", '_DIGITS = re.compile(r"[0-9]+")', r'_DIGITS = re.compile(r"\d+")',
     "P3/P5: Unicode digits are read as numbers (only safe while the character check holds)"),
    ("src/cronproof/_parse.py", r'_ALLOWED = re.compile(r"[A-Za-z0-9 \t*,\-/@#?]")', r'_ALLOWED = re.compile(r"[\w \t*,\-/@#?]")',
     "P3: non-ASCII letters and digits are let through"),
    ("src/cronproof/_check.py", "        if after > before:  # gap", "        if after < before:  # gap",
     "C5: check calls a gap an overlap"),
    ("src/cronproof/cli.py", "    if kind == GAP:\n        raise UsageError", "    if False:\n        raise UsageError",
     "C2: a --from time that does not exist is silently accepted"),
    ("src/cronproof/_days.py", "        days = dom_days & dow_days  # D3", "        days = dom_days | dow_days  # D3",
     "D3: the AND rule acts like OR"),
    ("src/cronproof/_search.py", "            d, h, mi = d + 1, 0, 0  # may run past", "            d, h, mi = d + 2, 0, 0  # may run past",
     "N6: the day jump skips a day"),
]


def apply(root, file, old, new):
    path = os.path.join(root, file)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    if text.count(old) != 1:
        raise SystemExit(f"bug text not found exactly once in {file}: {old!r}")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text.replace(old, new))


def run_one(i, bug):
    file, old, new, why = bug
    with tempfile.TemporaryDirectory(prefix="cronproof-bug-") as tmp:
        for part in ("src", "tests"):
            shutil.copytree(os.path.join(ROOT, part), os.path.join(tmp, part),
                            ignore=shutil.ignore_patterns("__pycache__", ".hypothesis"))
        apply(tmp, file, old, new)
        env = dict(os.environ, PYTHONPATH=os.path.join(tmp, "src"), PYTHONDONTWRITEBYTECODE="1")
        t = time.time()
        # test_plant_bugs_list.py checks this file against the real source, and test_mutation_gate.py tests a tool
        # outside the package, so both are left out of planted runs
        p = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "--no-header",
                            "-o", "addopts=", "--ignore", "tests/test_plant_bugs_list.py",
                            "--ignore", "tests/test_mutation_gate.py", "tests"],
                           cwd=tmp, env=env, capture_output=True, text=True)
        took = time.time() - t
    failed = re.search(r"^FAILED (.+?)(?: - .*)?$", p.stdout, re.M)
    # Only a failing test counts. A crash while collecting tests would also exit non-zero, but proves nothing.
    caught = p.returncode == 1 and failed is not None
    status = "CAUGHT" if caught else ("BROKEN" if p.returncode not in (0, 1) or failed is None and p.returncode
                                      else "MISSED")
    by = failed.group(1).split("::", 1)[-1] if failed else ""
    print(f"{i:2d}  {status:7} {took:5.1f}s  {why}" + (f"\n      by {by}" if by else ""), flush=True)
    if status == "BROKEN":
        print(p.stdout[-1500:], p.stderr[-1500:], sep="\n")
    return caught


def main(argv):
    picked = [int(a) for a in argv] or range(1, len(BUGS) + 1)
    results = [run_one(i, BUGS[i - 1]) for i in picked]
    print(f"\n{sum(results)} of {len(results)} planted bugs caught by the test suite")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
