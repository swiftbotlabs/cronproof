#!/usr/bin/env python3
"""Fail if a number the README states differs from what the repository says. Standard library only.

    python tools/check_claims.py                 # exit 0 if every claim matches, 1 if not, 2 if a fact can't be read
    python tools/check_claims.py --self-test     # the positive control (below)
    options: --readme FILE (default README.md), --python PY (the Python that has pytest; default .venv's if it
             exists, else this one), --next-commit (count one more commit: use it just before committing)

Every fact is recomputed from its own source, never from the README:

  tests       pytest --collect-only on tests/ (the count pytest prints must equal the node ids it lists)
  mutation    the summary block of docs/mutation.md (mutants, killed, timeouts and crashes, survivors), and the
              survivors must all be listed in docs/mutation/equivalent.txt
  planted     the last line of docs/plant_bugs.txt, and the BUGS list in tools/plant_bugs.py must be as long
  commits     git rev-list --count HEAD (a shallow clone is refused: its count is wrong)
  edge cases  the rows of docs/edge-cases.md, which must also be exactly what tools/edge_cases.py generates now
  DST cases   the results in docs/differential/run.json; hostile cases: the rows in docs/hostile-data/cronproof.json
  links       each line link in docs/walkthrough.md must land on the line that defines the name it shows

Then every place the README states one of these is found by a pattern, and each must equal the fact. A claim with
no match at all fails too, so a reworded README cannot pass by no longer saying anything. This is not a pytest test
on purpose: the test count is one of the facts it checks.

--self-test proves the check can fail: for every claim it makes a copy of the README with that number changed (and
one with it deleted), and the check must reject each copy, while the real README must pass.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_README = 1_000_000  # bytes: a README larger than this is refused, not read


class FactError(Exception):
    """A fact could not be read from its source (exit 2)."""


def default_python() -> str:
    venv = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(venv) if venv.is_file() else sys.executable


def collect_tests(python: str) -> list:
    """pytest's own node ids for the whole suite, as `pytest --collect-only` lists them."""
    cmd = [python, "-m", "pytest", "--collect-only", "-q", "-o", "addopts=", "-p", "no:cacheprovider", "tests"]
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=600, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    if p.returncode != 0:
        raise FactError(f"pytest --collect-only failed (exit {p.returncode}):\n{(p.stdout + p.stderr)[-2000:]}")
    ids = [line for line in p.stdout.splitlines() if line.startswith("tests/") and "::" in line]
    said = re.search(r"^(\d+) tests? collected", p.stdout, re.M)
    if not said or int(said.group(1)) != len(ids) or not ids:
        raise FactError(f"pytest listed {len(ids)} node ids but said {said.group(0) if said else 'nothing'}")
    return ids


def _read(rel: str) -> str:
    path = ROOT / rel
    if not path.is_file():
        raise FactError(f"missing {rel}")
    return path.read_text(encoding="utf-8")


def mutation_facts() -> dict:
    text = _read("docs/mutation.md")
    m = {
        "mutants": re.search(r"^mutants: (\d+)$", text, re.M),
        "killed": re.search(r"^killed: (\d+) \((\d+) by a failing test, (\d+) by a timeout, (\d+) by a crash\)$",
                            text, re.M),
        "survived": re.search(r"^survived: (\d+), of which listed as equivalent with a reason: (\d+)$", text, re.M),
        "gate": re.search(r"^GATE: (\w+)$", text, re.M),
    }
    if not all(m.values()):
        raise FactError("docs/mutation.md: the summary block is not in the expected form")
    total, killed = int(m["mutants"].group(1)), int(m["killed"].group(1))
    by_test, by_timeout, by_crash = (int(m["killed"].group(i)) for i in (2, 3, 4))
    survived, listed = int(m["survived"].group(1)), int(m["survived"].group(2))
    equivalent_file = [line for line in _read("docs/mutation/equivalent.txt").splitlines()
                       if line.strip() and not line.lstrip().startswith("#")]
    problems = []
    if by_test + by_timeout + by_crash != killed:
        problems.append("killed is not the sum of its parts")
    if killed + survived != total:
        problems.append("killed + survived is not the number of mutants")
    if listed != survived or len(equivalent_file) != survived:
        problems.append(f"{survived} survivors, {listed} listed, {len(equivalent_file)} in equivalent.txt")
    if m["gate"].group(1) != "PASS":
        problems.append("the gate did not pass")
    if problems:
        raise FactError("docs/mutation.md: " + "; ".join(problems))
    return {"total": total, "killed": killed, "stopped": by_timeout + by_crash, "equivalent": survived}


def planted_facts() -> dict:
    last = re.search(r"^(\d+) of (\d+) planted bugs caught by the test suite$", _read("docs/plant_bugs.txt"), re.M)
    if not last:
        raise FactError("docs/plant_bugs.txt: no 'N of M planted bugs caught' line")
    tree = ast.parse(_read("tools/plant_bugs.py"))
    bugs = [n.value for n in ast.walk(tree) if isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "BUGS" for t in n.targets)]
    if len(bugs) != 1 or not isinstance(bugs[0], ast.List):
        raise FactError("tools/plant_bugs.py: no BUGS list")
    caught, planted = int(last.group(1)), int(last.group(2))
    if planted != len(bugs[0].elts):
        raise FactError(f"docs/plant_bugs.txt ran {planted} bugs, tools/plant_bugs.py has {len(bugs[0].elts)}")
    return {"caught": caught, "planted": planted}


def commit_count(next_commit: bool) -> int:
    def git(*args):
        p = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=60)
        if p.returncode != 0:
            raise FactError(f"git {' '.join(args)} failed: {p.stderr.strip()[:300]}")
        return p.stdout.strip()

    if git("rev-parse", "--is-shallow-repository") != "false":
        raise FactError("this is a shallow clone, so the commit count is wrong (CI: checkout with fetch-depth: 0)")
    return int(git("rev-list", "--count", "HEAD")) + (1 if next_commit else 0)


def edge_case_facts(node_ids: list) -> dict:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import edge_cases

    fresh = edge_cases.render(node_ids)
    on_disk = _read(edge_cases.OUT).replace("\r\n", "\n")
    if fresh != on_disk:
        raise FactError(f"{edge_cases.OUT} is stale: run python tools/edge_cases.py")
    return {"rows": edge_cases.row_count(), "handled": edge_cases.handled_count()}


def walkthrough_links() -> int:
    """Every [`name`](../src/cronproof/FILE.py#Ln) in docs/walkthrough.md must point at the line defining name."""
    links = re.findall(r"\[`(\w+)`\]\(\.\./src/cronproof/(\w+\.py)#L(\d+)\)", _read("docs/walkthrough.md"))
    if not links:
        raise FactError("docs/walkthrough.md: no line links found")
    for name, file, line in links:
        lines = _read(f"src/cronproof/{file}").splitlines()
        text = lines[int(line) - 1] if 0 < int(line) <= len(lines) else ""
        if not re.match(rf"\s*(?:def|class) {name}\b|{name} = ", text):
            raise FactError(f"docs/walkthrough.md: {file}#L{line} is not where {name} is defined")
    return len(links)


def other_facts() -> dict:
    try:
        run = json.loads(_read("docs/differential/run.json"))
        hostile = json.loads(_read("docs/hostile-data/cronproof.json"))
        return {"dst_cases": len(run["results"]), "hostile_cases": len(hostile["rows"])}
    except (ValueError, KeyError, TypeError) as e:
        raise FactError(f"differential data unreadable: {e}") from None


def gather(python: str, next_commit: bool) -> dict:
    ids = collect_tests(python)
    return {"tests": len(ids), "mutation": mutation_facts(), "planted": planted_facts(),
            "commits": commit_count(next_commit), "edge": edge_case_facts(ids), "links": walkthrough_links(),
            **other_facts()}


def claims(f: dict) -> list:
    """(name, pattern, the values its groups must have). Each pattern must match at least once."""
    mu, pl = f["mutation"], f["planted"]
    return [
        ("tests in the table", r"\| Tests \| \*\*(\d+)\*\*", (f["tests"],)),
        ("tests anywhere", r"\b(\d+) tests\b", (f["tests"],)),
        ("mutants killed of total", r"\*\*(\d+) of (\d+)\*\* mutants killed", (mu["killed"], mu["total"])),
        ("equivalent mutants (table)", r"the other (\d+) are equivalent", (mu["equivalent"],)),
        ("mutants made", r"made (\d+) small changes", (mu["total"],)),
        ("mutants caught, stopped", r"(\d+) were caught \((\d+) of them because the tests stopped finishing",
         (mu["killed"], mu["stopped"])),
        ("equivalent mutants (text)", r"The other (\d+) cannot be caught", (mu["equivalent"],)),
        ("planted bugs caught", r"(\d+) of (\d+) caught", (pl["caught"], pl["planted"])),
        ("planted bugs made", r"plants (\d+) realistic bugs", (pl["planted"],)),
        ("commits", r"\b(\d+) commits\b", (f["commits"],)),
        ("edge cases", r"\b(\d+) edge cases\b", (f["edge"]["rows"],)),
        ("DST cases", r"\b(\d+) DST cases\b", (f["dst_cases"],)),
        ("hostile cases", r"\b(\d+) hostile cases\b", (f["hostile_cases"],)),
    ]


def check(text: str, facts: dict) -> list:
    """Every problem found: a claim that differs from the fact, or a claim the README no longer makes."""
    problems = []
    for name, pattern, want in claims(facts):
        found = list(re.finditer(pattern, text))
        if not found:
            problems.append(f"{name}: the README no longer states it (pattern {pattern!r})")
        for m in found:
            got = tuple(int(g) for g in m.groups())
            if got != want:
                line = text.count("\n", 0, m.start()) + 1
                problems.append(f"{name}: README line {line} says {m.group(0)!r}, the repository says "
                                f"{', '.join(map(str, want))}")
    return problems


def self_test(text: str, facts: dict) -> int:
    """Positive control: change or delete each claimed number in a copy of the README; each copy must fail."""
    if check(text, facts):
        print("self-test: the real README already fails, so the controls prove nothing")
        return 1
    tried = caught = 0
    for name, pattern, _ in claims(facts):
        found = list(re.finditer(pattern, text))
        start, end = found[0].span(1)
        number = int(found[0].group(1))
        changed = text[:start] + str(number + 1) + text[end:]  # one place says a wrong number
        deleted = text
        for m in reversed(found):  # the README stops stating the claim anywhere
            deleted = deleted[:m.start(1)] + deleted[m.end(1):]
        for label, copy in ((f"{number} -> {number + 1} at its first mention", changed),
                            (f"removed from all {len(found)} mentions", deleted)):
            tried += 1
            failed = [p for p in check(copy, facts) if p.startswith(name + ":")]
            caught += bool(failed)
            print(f"{'CAUGHT' if failed else 'MISSED'}  {name}: {label}")
    print(f"self-test: {caught} of {tried} wrong READMEs rejected")
    return 0 if tried and caught == tried else 1


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--readme", default=str(ROOT / "README.md"))
    p.add_argument("--python", default=None, help="the Python that has pytest (default: .venv's, else this one)")
    p.add_argument("--next-commit", action="store_true", help="count one more commit than HEAD has")
    p.add_argument("--self-test", action="store_true", help="prove that a README with a wrong number fails")
    args = p.parse_args(argv)
    readme = Path(args.readme)
    if readme.is_symlink() or not readme.is_file() or readme.stat().st_size > MAX_README:
        print(f"check_claims: {readme} is not a regular file under {MAX_README} bytes", file=sys.stderr)
        return 2
    text = readme.read_text(encoding="utf-8")
    try:
        facts = gather(args.python or default_python(), args.next_commit)
    except (FactError, subprocess.TimeoutExpired, OSError) as e:
        print(f"check_claims: {e}", file=sys.stderr)
        return 2
    mu = facts["mutation"]
    print(f"facts: {facts['tests']} tests; mutants {mu['killed']} of {mu['total']} killed ({mu['stopped']} by a "
          f"timeout or crash), {mu['equivalent']} equivalent; planted bugs {facts['planted']['caught']} of "
          f"{facts['planted']['planted']}; {facts['commits']} commits; {facts['edge']['rows']} edge cases "
          f"({facts['edge']['handled']} handled); {facts['dst_cases']} DST cases; {facts['hostile_cases']} hostile "
          f"cases; {facts['links']} walkthrough line links point at their definitions")
    if args.self_test:
        return self_test(text, facts)
    problems = check(text, facts)
    for line in problems:
        print("WRONG  " + line)
    n = len(claims(facts))
    print(f"{readme.name}: {n - len({q.split(':')[0] for q in problems})} of {n} claims match the repository")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
