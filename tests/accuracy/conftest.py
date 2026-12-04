"""Prints precision and recall per rule after the labeled accuracy tests."""

import pytest

from tests.accuracy.labels import RESULTS, counts_by_rule


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    if not RESULTS:
        return
    terminalreporter.section("labeled accuracy")
    terminalreporter.write_line(
        f"{'rule':<20} {'TP':>4} {'FP':>4} {'FN':>4} {'precision':>10} {'recall':>8}"
    )
    for rule, counts in sorted(counts_by_rule(RESULTS.values()).items()):
        terminalreporter.write_line(
            f"{rule:<20} {counts.true_positives:>4} {counts.false_positives:>4} "
            f"{counts.false_negatives:>4} {counts.precision:>10.0%} {counts.recall:>8.0%}"
        )
    wrong = sum(len(comparison.wrongly_marked()) for comparison in RESULTS.values())
    terminalreporter.write_line(f"findings with a wrong confidence or fixability: {wrong}")
