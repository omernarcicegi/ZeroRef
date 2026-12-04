"""Prints precision and recall per rule after the labeled accuracy tests."""

import pytest

from tests.accuracy.labels import Comparison

# The comparison of each fixture project, by name.
RESULTS: dict[str, Comparison] = {}


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    if not RESULTS:
        return
    counts: dict[str, list[int]] = {}  # rule: [true positives, false positives, false negatives]
    for comparison in RESULTS.values():
        for expected, _ in comparison.matched:
            counts.setdefault(expected.rule, [0, 0, 0])[0] += 1
        for actual in comparison.unexpected:
            counts.setdefault(actual.rule, [0, 0, 0])[1] += 1
        for expected in comparison.missed:
            counts.setdefault(expected.rule, [0, 0, 0])[2] += 1
    terminalreporter.section("labeled accuracy")
    terminalreporter.write_line(
        f"{'rule':<20} {'TP':>4} {'FP':>4} {'FN':>4} {'precision':>10} {'recall':>8}"
    )
    for rule, (true, false, missed) in sorted(counts.items()):
        precision = true / (true + false) if true + false else 1.0
        recall = true / (true + missed) if true + missed else 1.0
        terminalreporter.write_line(
            f"{rule:<20} {true:>4} {false:>4} {missed:>4} {precision:>10.0%} {recall:>8.0%}"
        )
    wrong = sum(len(comparison.wrongly_marked()) for comparison in RESULTS.values())
    terminalreporter.write_line(f"findings with a wrong confidence or fixability: {wrong}")
