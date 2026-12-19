"""The mutation gate (tools/mutation.py) fails closed: an unexplained survivor, a stale excuse, an unknown status or
an empty run all fail it; only a run where every survivor is explained passes."""

import importlib.util
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "mutation.py"
spec = importlib.util.spec_from_file_location("mutation_tool", TOOL)
mutation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mutation)

A, B, C = "cronproof._parse.x_f__mutmut_1", "cronproof._parse.x_f__mutmut_2", "cronproof._zone.x_g__mutmut_3"


def test_all_killed_passes():
    lines, ok = mutation.gate({A: "killed", B: "timeout"}, {})
    assert ok and lines[-1] == "GATE: PASS" and "score: 2/2 killed; 2/2 killed or explained" in lines


def test_explained_survivor_passes():
    lines, ok = mutation.gate({A: "killed", B: "survived"}, {B: "weekday 7 and 0 are the same day"})
    assert ok and "score: 1/2 killed; 2/2 killed or explained" in lines


@pytest.mark.parametrize("statuses, equivalent, why", [
    ({A: "killed", B: "survived"}, {}, "UNEXPLAINED survivor: " + B),         # the positive control
    ({A: "killed", B: "no tests"}, {}, "UNEXPLAINED survivor: " + B),
    ({A: "killed", B: "not checked"}, {}, "UNEXPLAINED survivor: " + B),     # an interrupted run is not a pass
    ({A: "killed"}, {A: "stale"}, "STALE entry"),
    ({A: "killed"}, {C: "not generated any more"}, "STALE entry"),
    ({A: "weird"}, {}, "UNKNOWN status 'weird'"),
    ({}, {}, "score: no mutants"),                                          # 0 checked is a failure
])
def test_gate_fails_closed(statuses, equivalent, why):
    lines, ok = mutation.gate(statuses, equivalent)
    assert not ok and lines[-1] == "GATE: FAIL" and any(why in line for line in lines), lines


def test_equivalent_file_needs_a_reason_and_no_duplicates(tmp_path):
    f = tmp_path / "eq.txt"
    f.write_text(f"# comment\n\n{A}  same value\n{B}\tcomment-free tab reason\n", encoding="utf-8")
    assert mutation.load_equivalent(f) == {A: "same value", B: "comment-free tab reason"}
    f.write_text(f"{A}\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="has no reason"):
        mutation.load_equivalent(f)
    f.write_text(f"{A} one\n{A} two\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="listed twice"):
        mutation.load_equivalent(f)


def test_the_real_list_parses_and_names_only_mutants():
    for name, reason in mutation.load_equivalent().items():
        assert name.startswith("cronproof.") and "__mutmut_" in name and len(reason) > 10, name


def test_a_hang_or_a_crash_counts_as_caught_and_is_reported_apart():
    lines, ok = mutation.gate({A: "killed", B: "timeout", C: "segfault"}, {})
    assert ok and "killed: 3 (1 by a failing test, 1 by a timeout, 1 by a crash)" in lines


def test_markdown_report_lists_every_equivalent_with_its_reason():
    statuses = {A: "killed", B: "survived", C: "killed"}
    lines, ok = mutation.gate(statuses, {B: "weekday 7 and 0 are the same day"})
    text = mutation.markdown(statuses, {B: "weekday 7 and 0 are the same day"}, lines)
    assert ok and f"- `{B}`: weekday 7 and 0 are the same day" in text
    assert "| `cronproof._parse` | 2 | 1 | 1 |" in text and "| `cronproof._zone` | 1 | 1 | 0 |" in text


def test_markdown_report_names_the_mutants_stopped_by_a_timeout_or_a_crash():
    statuses = {A: "killed", B: "timeout", C: "segfault"}
    lines, ok = mutation.gate(statuses, {})
    text = mutation.markdown(statuses, {}, lines)
    assert ok and f"- `{B}` (timeout)" in text and f"- `{C}` (segfault)" in text and f"- `{A}`" not in text
    assert "## Caught by a timeout or a crash" not in mutation.markdown({A: "killed"}, {}, lines)
